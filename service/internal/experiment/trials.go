// Package experiment crosses write faults with concurrent fact changes against each
// contract, over real HTTP and PostgreSQL, and scores what became durable.
package experiment

import (
	"context"
	"errors"
	"fmt"
	"math/rand/v2"
	"net/http"
	"net/http/httptest"
	"sync"
	"time"

	"github.com/vishwanathmuthuraman/erp-agent/service/internal/api"
	"github.com/vishwanathmuthuraman/erp-agent/service/internal/fault"
	"github.com/vishwanathmuthuraman/erp-agent/service/internal/recovery"
	"github.com/vishwanathmuthuraman/erp-agent/service/internal/store"
)

// Arm is one server contract together with one client recovery strategy.
type Arm struct {
	Contract store.Contract    `json:"contract"`
	Strategy recovery.Strategy `json:"strategy"`
}

// Arms are the compared designs, weakest first.
var Arms = []Arm{
	{store.Plain, recovery.Resend},
	{store.KeyOnly, recovery.Resend},
	{store.KeyOnly, recovery.Recheck},
	{store.CheckFirst, recovery.Resend},
	{store.Guarded, recovery.Resend},
	{store.CommitOrClose, recovery.Resend},
}

// Change classes. An undone change invalidates the approval and later restores it.
const (
	NoChange  = "none"
	Benign    = "benign"
	Permanent = "permanent"
	Undone    = "undone"
)

var changeClasses = []string{NoChange, Benign, Permanent, Undone}

// Timing of the synthetic schedule. These values set how often faults and changes
// meet, so rates describe this schedule and are not production frequencies.
const (
	clientTimeout = 2 * time.Millisecond
	clientPause   = 2 * time.Millisecond
	maxDelay      = 20 * time.Millisecond
	changeWindow  = 20 * time.Millisecond
	maxOutage     = 10 * time.Millisecond
)

// Plan is one trial's schedule. Every arm runs the same plans.
type Plan struct {
	Fault    fault.Kind
	Delay    time.Duration
	Class    string
	Fact     store.Fact
	ChangeAt time.Duration
	UndoneAt time.Duration
}

// Plans builds the schedule: every fault and change class, n times each.
func Plans(seed uint64, n int) []Plan {
	rng := rand.New(rand.NewPCG(seed, 0x5265747279)) // not used for security
	uniform := func(limit time.Duration) time.Duration {
		return time.Duration(rng.Int64N(int64(limit)))
	}
	var plans []Plan
	for i := range n {
		for _, kind := range fault.Kinds {
			for _, class := range changeClasses {
				p := Plan{Fault: kind, Class: class, ChangeAt: uniform(changeWindow)}
				if kind == fault.Delayed {
					p.Delay = clientTimeout + uniform(maxDelay)
				}
				switch class {
				case NoChange:
					p.ChangeAt = 0
				case Benign:
					p.Fact = store.ContactChange
				default:
					p.Fact = store.Invalidating[i%len(store.Invalidating)]
				}
				if class == Undone {
					p.UndoneAt = p.ChangeAt + time.Millisecond + uniform(maxOutage)
				}
				plans = append(plans, p)
			}
		}
	}
	rng.Shuffle(len(plans), func(i, j int) { plans[i], plans[j] = plans[j], plans[i] })
	return plans
}

// Trial is one scored run.
type Trial struct {
	Contract store.Contract    `json:"contract"`
	Strategy recovery.Strategy `json:"strategy"`
	Plan     int               `json:"plan"`
	Fault    fault.Kind        `json:"fault"`
	Change   string            `json:"change"`
	Fact     store.Fact        `json:"fact,omitempty"`
	Reported bool              `json:"reported_completed"`

	Effects int `json:"effects"`
	// UnsafeRecovery and UnsafeOriginal count effects that became durable while the
	// approval was invalid, by the delivery that caused them.
	UnsafeRecovery int   `json:"unsafe_recovery"`
	UnsafeOriginal int   `json:"unsafe_original"`
	QuantityAdded  int64 `json:"quantity_added"`
}

func runTrial(ctx context.Context, s *store.Store, base string, transport http.RoundTripper,
	id string, strategy recovery.Strategy, p Plan) (bool, error) {
	if err := s.Seed(ctx, id); err != nil {
		return false, err
	}
	faulty := &fault.Transport{
		Base: transport, Kind: p.Fault, Delay: p.Delay, Timeout: clientTimeout,
	}
	client := &recovery.Client{
		HTTP: &http.Client{Transport: faulty}, Base: base, Pause: clientPause,
	}
	var changer sync.WaitGroup
	var changeErr error
	if p.Class != NoChange {
		start := time.Now()
		changer.Go(func() {
			time.Sleep(time.Until(start.Add(p.ChangeAt)))
			changeErr = s.Change(ctx, id, p.Fact, false)
			if changeErr == nil && p.Class == Undone {
				time.Sleep(time.Until(start.Add(p.UndoneAt)))
				changeErr = s.Change(ctx, id, p.Fact, true)
			}
		})
	}
	reported, err := client.Run(ctx, id, strategy)
	changer.Wait()
	return reported, errors.Join(err, changeErr, faulty.Wait())
}

// RunArm runs every plan against one arm, in an emptied database, and then audits it.
func RunArm(ctx context.Context, s *store.Store, arm Arm, plans []Plan, workers int) ([]Trial, error) {
	if err := s.Reset(ctx); err != nil {
		return nil, err
	}
	server := httptest.NewServer(api.Handler(s, arm.Contract))
	defer server.Close()
	transport := &http.Transport{MaxIdleConnsPerHost: 4 * workers}
	defer transport.CloseIdleConnections()

	trials := make([]Trial, len(plans))
	failures := make([]error, len(plans))
	jobs := make(chan int)
	var pool sync.WaitGroup
	prefix := fmt.Sprintf("%s-%s-", arm.Contract, arm.Strategy)
	for range workers {
		pool.Go(func() {
			for i := range jobs {
				p := plans[i]
				reported, err := runTrial(ctx, s, server.URL, transport,
					fmt.Sprintf("%s%d", prefix, i), arm.Strategy, p)
				failures[i] = err
				trials[i] = Trial{
					Contract: arm.Contract, Strategy: arm.Strategy, Plan: i,
					Fault: p.Fault, Change: p.Class, Fact: p.Fact, Reported: reported,
				}
			}
		})
	}
	for i := range plans {
		jobs <- i
	}
	close(jobs)
	pool.Wait()
	if err := errors.Join(failures...); err != nil {
		return nil, err
	}
	return trials, audit(ctx, s, prefix, trials)
}
