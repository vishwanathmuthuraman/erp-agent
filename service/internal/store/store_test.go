package store_test

import (
	"context"
	"fmt"
	"os"
	"sync"
	"testing"
	"time"

	"github.com/vishwanathmuthuraman/erp-agent/service/internal/pgtemp"
	"github.com/vishwanathmuthuraman/erp-agent/service/internal/store"
)

var s *store.Store

func TestMain(m *testing.M) {
	ctx := context.Background()
	cluster, err := pgtemp.Start(ctx, 24)
	if err != nil {
		fmt.Fprintln(os.Stderr, err)
		os.Exit(1)
	}
	s = store.New(cluster.Pool)
	code := 1
	if err := s.Migrate(ctx); err != nil {
		fmt.Fprintln(os.Stderr, err)
	} else {
		code = m.Run()
	}
	if err := cluster.Stop(); err != nil {
		fmt.Fprintln(os.Stderr, err)
		code = 1
	}
	os.Exit(code)
}

func seed(t *testing.T) string {
	t.Helper()
	if err := s.Seed(t.Context(), t.Name()); err != nil {
		t.Fatal(err)
	}
	return t.Name()
}

func change(t *testing.T, id string, fact store.Fact, undo bool) {
	t.Helper()
	if err := s.Change(t.Context(), id, fact, undo); err != nil {
		t.Fatal(err)
	}
}

func apply(t *testing.T, c store.Contract, id, key string) store.Status {
	t.Helper()
	status, err := s.Apply(t.Context(), c, store.Write{OperationID: id, Key: key, Delivery: "recovery"})
	if err != nil {
		t.Fatal(err)
	}
	return status
}

func expect(t *testing.T, id string, amendments int, closed bool) {
	t.Helper()
	got, err := s.Lookup(t.Context(), id)
	if err != nil {
		t.Fatal(err)
	}
	if got != (store.Record{Amendments: amendments, Closed: closed}) {
		t.Fatalf("durable state %+v, want %d amendments, closed %t", got, amendments, closed)
	}
}

func TestSameKeyAppliesOnceExceptUnderPlain(t *testing.T) {
	for _, c := range store.Contracts {
		t.Run(string(c), func(t *testing.T) {
			id := seed(t)
			if got := apply(t, c, id, id); got != store.Applied {
				t.Fatalf("first write: %s", got)
			}
			want, effects := store.Replayed, 1
			if c == store.Plain {
				want, effects = store.Applied, 2
			}
			if got := apply(t, c, id, id); got != want {
				t.Fatalf("second write: %s, want %s", got, want)
			}
			expect(t, id, effects, false)
		})
	}
}

func TestEachInvalidatingFactIsRefusedByCheckingContracts(t *testing.T) {
	for _, c := range store.Contracts {
		for _, fact := range store.Invalidating {
			t.Run(fmt.Sprintf("%s/%s", c, fact), func(t *testing.T) {
				id := seed(t)
				change(t, id, fact, false)
				if c == store.Plain || c == store.KeyOnly {
					if got := apply(t, c, id, id); got != store.Applied {
						t.Fatalf("an unchecked contract answered %s", got)
					}
					return
				}
				if got := apply(t, c, id, id); got != store.Refused {
					t.Fatalf("got %s, want refused", got)
				}
				expect(t, id, 0, c == store.CommitOrClose)
			})
		}
	}
}

func TestBenignChangeIsNotRefused(t *testing.T) {
	for _, c := range store.Contracts {
		t.Run(string(c), func(t *testing.T) {
			id := seed(t)
			change(t, id, store.ContactChange, false)
			if got := apply(t, c, id, id); got != store.Applied {
				t.Fatalf("got %s", got)
			}
		})
	}
}

// The difference between the two strongest contracts: a late delivery that arrives
// after a refusal, once the approval is valid again.
func TestOnlyAClosedKeyStopsALateDeliveryAfterRefusal(t *testing.T) {
	for c, want := range map[store.Contract]store.Status{
		store.Guarded: store.Applied, store.CommitOrClose: store.Refused,
	} {
		t.Run(string(c), func(t *testing.T) {
			id := seed(t)
			change(t, id, store.SupplierHold, false)
			if got := apply(t, c, id, id); got != store.Refused {
				t.Fatalf("resend during the hold: %s", got)
			}
			change(t, id, store.SupplierHold, true)
			if got := apply(t, c, id, id); got != want {
				t.Fatalf("late delivery: %s, want %s", got, want)
			}
		})
	}
}

func TestSuccessIsReplayedEvenAfterTheApprovalLapses(t *testing.T) {
	for _, c := range store.Contracts[1:] {
		t.Run(string(c), func(t *testing.T) {
			id := seed(t)
			apply(t, c, id, id)
			change(t, id, store.Revocation, false)
			if got := apply(t, c, id, id); got != store.Replayed {
				t.Fatalf("got %s, want replayed", got)
			}
			expect(t, id, 1, false)
		})
	}
}

func TestAKeyCannotMoveToAnotherOperation(t *testing.T) {
	id := seed(t)
	if err := s.Seed(t.Context(), id+"-other"); err != nil {
		t.Fatal(err)
	}
	apply(t, store.KeyOnly, id, "shared-key")
	_, err := s.Apply(t.Context(), store.KeyOnly,
		store.Write{OperationID: id + "-other", Key: "shared-key", Delivery: "recovery"})
	if err == nil {
		t.Fatal("a reused key was accepted for a different operation")
	}
	expect(t, id+"-other", 0, false)
}

func TestConcurrentDeliveriesOfOneKeyApplyOnce(t *testing.T) {
	for _, c := range store.Contracts[1:] {
		t.Run(string(c), func(t *testing.T) {
			id := seed(t)
			var group sync.WaitGroup
			for range 16 {
				group.Go(func() {
					if _, err := s.Apply(context.Background(), c,
						store.Write{OperationID: id, Key: id, Delivery: "recovery"}); err != nil {
						t.Error(err)
					}
				})
			}
			group.Wait()
			expect(t, id, 1, false)
		})
	}
}

// A guarded write that meets an uncommitted change must wait for it and then obey it.
func TestGuardWaitsForAnUncommittedChange(t *testing.T) {
	for _, c := range []store.Contract{store.KeyOnly, store.CheckFirst, store.Guarded, store.CommitOrClose} {
		t.Run(string(c), func(t *testing.T) {
			id := seed(t)
			tx, err := s.Pool().Begin(t.Context())
			if err != nil {
				t.Fatal(err)
			}
			if _, err := tx.Exec(t.Context(),
				`UPDATE suppliers SET status = 'on_hold' WHERE id = $1`, id); err != nil {
				t.Fatal(err)
			}
			answer := make(chan store.Status, 1)
			go func() {
				status, err := s.Apply(context.Background(), c,
					store.Write{OperationID: id, Key: id, Delivery: "recovery"})
				if err != nil {
					t.Error(err)
				}
				answer <- status
			}()
			guarded := c == store.Guarded || c == store.CommitOrClose
			select {
			case got := <-answer:
				if guarded {
					t.Fatalf("the guard answered %s before the change was decided", got)
				}
				answer <- got
			case <-time.After(300 * time.Millisecond):
				if !guarded {
					t.Fatal("an unguarded contract blocked on a fact change")
				}
			}
			if err := tx.Commit(t.Context()); err != nil {
				t.Fatal(err)
			}
			want := store.Applied // the unsafe race, reproduced deterministically
			if guarded {
				want = store.Refused
			}
			if got := <-answer; got != want {
				t.Fatalf("got %s, want %s", got, want)
			}
		})
	}
}

func TestUnknownOperation(t *testing.T) {
	for _, c := range store.Contracts {
		if status, err := s.Apply(t.Context(), c,
			store.Write{OperationID: "missing", Key: "k-" + string(c), Delivery: "recovery"}); err == nil {
			t.Errorf("%s accepted an unknown operation: %s", c, status)
		}
	}
}
