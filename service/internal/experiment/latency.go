package experiment

import (
	"context"
	"fmt"
	"math/rand/v2"
	"slices"
	"sync"
	"time"

	"github.com/vishwanathmuthuraman/erp-agent/service/internal/store"
)

// Workload is one load shape for the latency comparison.
type Workload struct {
	Name    string
	Clients int
	Writes  int
	// Suppliers is how many supplier, price and policy rows the orders share.
	Suppliers int
}

// Workloads covers no concurrency, concurrency, and concurrency with hot fact rows,
// where the guard's share locks meet each other.
var Workloads = []Workload{
	{Name: "1 client", Clients: 1, Writes: 2_000, Suppliers: 2_000},
	{Name: "16 clients", Clients: 16, Writes: 8_000, Suppliers: 8_000},
	{Name: "16 clients, 10 shared suppliers", Clients: 16, Writes: 8_000, Suppliers: 10},
}

// Latency is the cost of one contract when nothing fails.
type Latency struct {
	Contract store.Contract `json:"contract"`
	Workload string         `json:"workload"`
	Round    int            `json:"round"`
	Writes   int            `json:"writes"`
	P50      float64        `json:"p50_ms"`
	P99      float64        `json:"p99_ms"`
	PerSec   float64        `json:"writes_per_second"`
}

const seedLatency = `
WITH suppliers_ AS (
    INSERT INTO suppliers (id, status, contact_email)
    SELECT $1 || i, 'active', 'orders@example.invalid' FROM generate_series(0, $3 - 1) i
), prices_ AS (
    INSERT INTO prices (supplier_id, unit_price_minor)
    SELECT $1 || i, 2000 FROM generate_series(0, $3 - 1) i
), policies_ AS (
    INSERT INTO policies (id, max_total_minor)
    SELECT $1 || i, 30000 FROM generate_series(0, $3 - 1) i
), orders_ AS (
    INSERT INTO orders (id, supplier_id, policy_id, quantity)
    SELECT $1 || i, $1 || (i % $3), $1 || (i % $3), 10 FROM generate_series(0, $2 - 1) i
)
INSERT INTO approvals (operation_id, order_id, quantity_before, quantity_delta, unit_price_minor)
SELECT $1 || i, $1 || i, 10, 5, 2000 FROM generate_series(0, $2 - 1) i`

func milliseconds(d time.Duration) float64 { return float64(d.Microseconds()) / 1000 }

// measure times first-time writes from closed-loop clients. It calls the store
// directly, so the figures exclude HTTP and isolate the contract itself.
func measure(ctx context.Context, s *store.Store, contract store.Contract, w Workload,
	round int) (Latency, error) {
	prefix := fmt.Sprintf("lat-%s-%d-%d-%d-", contract, w.Clients, w.Suppliers, round)
	if _, err := s.Pool().Exec(ctx, seedLatency, prefix, w.Writes, w.Suppliers); err != nil {
		return Latency{}, err
	}
	if _, err := s.Pool().Exec(ctx,
		"ANALYZE suppliers, prices, policies, orders, approvals"); err != nil {
		return Latency{}, err
	}
	samples := make([]time.Duration, w.Writes)
	failures := make([]error, w.Clients)
	start := time.Now()
	var group sync.WaitGroup
	for c := range w.Clients {
		group.Go(func() {
			for i := c; i < w.Writes; i += w.Clients {
				id := fmt.Sprintf("%s%d", prefix, i)
				began := time.Now()
				status, err := s.Apply(ctx, contract,
					store.Write{OperationID: id, Key: id, Delivery: "original"})
				samples[i] = time.Since(began)
				if err != nil || status != store.Applied {
					failures[c] = fmt.Errorf("write %s: status %q, error %v", id, status, err)
					return
				}
			}
		})
	}
	group.Wait()
	elapsed := time.Since(start)
	for _, err := range failures {
		if err != nil {
			return Latency{}, err
		}
	}
	slices.Sort(samples)
	return Latency{
		Contract: contract, Workload: w.Name, Round: round, Writes: w.Writes,
		P50: milliseconds(samples[w.Writes/2]), P99: milliseconds(samples[w.Writes*99/100]),
		PerSec: float64(w.Writes) / elapsed.Seconds(),
	}, nil
}

// MeasureLatency runs the contracts in a new random order within each round, so slow
// drift on the machine does not favor any one of them.
func MeasureLatency(ctx context.Context, s *store.Store, seed uint64, rounds int) ([]Latency, error) {
	rng := rand.New(rand.NewPCG(seed, 1))
	var results []Latency
	for round := range rounds {
		for _, workload := range Workloads {
			order := slices.Clone(store.Contracts)
			rng.Shuffle(len(order), func(i, j int) { order[i], order[j] = order[j], order[i] })
			for _, contract := range order {
				result, err := measure(ctx, s, contract, workload, round)
				if err != nil {
					return nil, err
				}
				results = append(results, result)
			}
		}
	}
	return results, nil
}
