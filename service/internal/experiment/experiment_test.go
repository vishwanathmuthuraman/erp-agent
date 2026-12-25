package experiment

import (
	"context"
	"reflect"
	"testing"

	"github.com/vishwanathmuthuraman/erp-agent/service/internal/fault"
	"github.com/vishwanathmuthuraman/erp-agent/service/internal/pgtemp"
	"github.com/vishwanathmuthuraman/erp-agent/service/internal/store"
)

func open(t *testing.T, connections int) *store.Store {
	t.Helper()
	cluster, err := pgtemp.Start(context.Background(), connections)
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() {
		if err := cluster.Stop(); err != nil {
			t.Error(err)
		}
	})
	s := store.New(cluster.Pool)
	if err := s.Migrate(context.Background()); err != nil {
		t.Fatal(err)
	}
	return s
}

func TestPlansAreReproducibleAndBalanced(t *testing.T) {
	plans := Plans(7, 40)
	if !reflect.DeepEqual(plans, Plans(7, 40)) {
		t.Fatal("the same seed gave a different schedule")
	}
	if reflect.DeepEqual(plans, Plans(8, 40)) {
		t.Fatal("the seed has no effect")
	}
	cells := map[[2]string]int{}
	for _, p := range plans {
		cells[[2]string{string(p.Fault), p.Class}]++
		if (p.Delay > 0) != (p.Fault == fault.Delayed) {
			t.Fatalf("delay does not match the fault: %+v", p)
		}
		if p.Class == Undone && p.UndoneAt <= p.ChangeAt {
			t.Fatalf("change undone before it happened: %+v", p)
		}
	}
	if len(cells) != 12 {
		t.Fatalf("%d cells, want 12", len(cells))
	}
	for cell, n := range cells {
		if n != 40 {
			t.Fatalf("cell %v has %d plans", cell, n)
		}
	}
}

// The claims of the paper that must hold on any machine, whatever its timing.
func TestContractGuarantees(t *testing.T) {
	const workers = 16
	s := open(t, 2*workers)
	plans := Plans(1, 40)
	for _, arm := range Arms {
		t.Run(string(arm.Contract)+"/"+string(arm.Strategy), func(t *testing.T) {
			trials, err := RunArm(t.Context(), s, arm, plans, workers)
			if err != nil {
				t.Fatal(err)
			}
			total := Summarise(arm, trials)
			t.Logf("%+v", total)
			if arm.Contract == store.Plain {
				if total.Duplicate == 0 {
					t.Error("the unprotected baseline should duplicate effects")
				}
				return
			}
			if total.Duplicate+total.Abandoned+total.FalseSuccess != 0 {
				t.Error("a keyed contract duplicated, abandoned or overclaimed work")
			}
			switch arm.Contract {
			case store.KeyOnly:
				if total.UnsafeRecovery+total.UnsafeOriginal == 0 {
					t.Error("the harness never exercised a stale approval")
				}
			case store.Guarded, store.CommitOrClose:
				if total.UnsafeRecovery+total.UnsafeOriginal != 0 {
					t.Error("a guarded write executed under an invalid approval")
				}
			}
			for _, trial := range trials {
				late := trial.Fault == fault.Delayed && trial.Change == Undone
				if arm.Contract == store.Guarded && !trial.Reported && trial.Effects > 0 && !late {
					t.Errorf("false failure outside the predicted case: %+v", trial)
				}
			}
			if arm.Contract == store.CommitOrClose && total.Sound != total.Trials {
				t.Errorf("%d of %d trials were unsound", total.Trials-total.Sound, total.Trials)
			}
		})
	}
}

// The audit must see a violation that is known to be there, and only that one.
func TestAuditDetectsEffectsUnderInvalidApproval(t *testing.T) {
	ctx := t.Context()
	s := open(t, 4)
	do := func(err error) {
		t.Helper()
		if err != nil {
			t.Fatal(err)
		}
	}
	write := func(id, delivery string) {
		t.Helper()
		_, err := s.Apply(ctx, store.KeyOnly, store.Write{OperationID: id, Key: id, Delivery: delivery})
		do(err)
	}
	for _, id := range []string{"x-0", "x-1", "x-2", "x-3"} {
		do(s.Seed(ctx, id))
	}
	write("x-0", "recovery") // before the change: valid
	do(s.Change(ctx, "x-0", store.SupplierHold, false))
	do(s.Change(ctx, "x-1", store.PriceChange, false))
	write("x-1", "recovery") // after it: unsafe
	do(s.Change(ctx, "x-2", store.Revocation, false))
	write("x-2", "original") // unsafe, by the original delivery
	do(s.Change(ctx, "x-3", store.LimitLowered, false))
	do(s.Change(ctx, "x-3", store.LimitLowered, true))
	write("x-3", "recovery") // the change was undone first: valid

	trials := make([]Trial, 4)
	do(audit(ctx, s, "x-", trials))
	for i, want := range [][2]int{{0, 0}, {1, 0}, {0, 1}, {0, 0}} {
		if got := [2]int{trials[i].UnsafeRecovery, trials[i].UnsafeOriginal}; got != want {
			t.Errorf("x-%d: unsafe counts %v, want %v", i, got, want)
		}
		if trials[i].Effects != 1 {
			t.Errorf("x-%d: %d effects", i, trials[i].Effects)
		}
	}
}

func TestSummarise(t *testing.T) {
	trials := []Trial{
		{Change: NoChange, Reported: true, Effects: 1},
		{Change: Permanent, Reported: false, Effects: 0},
		{Change: Benign, Reported: false, Effects: 0},
		{Change: NoChange, Reported: true, Effects: 2},
		{Change: Undone, Reported: false, Effects: 1},
		{Change: Permanent, Reported: true, Effects: 1, UnsafeRecovery: 1},
		{Change: Permanent, Reported: true, Effects: 1, UnsafeOriginal: 1},
	}
	want := Totals{Trials: 7, Duplicate: 1, UnsafeRecovery: 1, UnsafeOriginal: 1,
		FalseSuccess: 1, FalseFailure: 1, Abandoned: 1, Sound: 2}
	if got := Summarise(Arm{}, trials); got != want {
		t.Fatalf("got %+v\nwant %+v", got, want)
	}
}

func TestLatencyRunsEveryContract(t *testing.T) {
	s := open(t, 16)
	small := Workload{Name: "test", Clients: 4, Writes: 40, Suppliers: 2}
	for _, contract := range store.Contracts {
		got, err := measure(t.Context(), s, contract, small, 0)
		if err != nil {
			t.Fatal(err)
		}
		if got.Writes != 40 || got.P50 <= 0 || got.P99 < got.P50 {
			t.Fatalf("implausible measurement %+v", got)
		}
	}
}
