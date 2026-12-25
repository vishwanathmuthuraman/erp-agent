package experiment

import (
	"context"
	"fmt"
	"strconv"
	"strings"

	"github.com/vishwanathmuthuraman/erp-agent/service/internal/store"
)

// auditQuery decides, for each durable amendment, whether the approval was valid when
// it committed: the latest validity event that committed strictly earlier wins, and an
// approval starts valid. A guarded write holds share locks until it commits, so any
// change that it raced with commits afterwards and is ordered correctly.
const auditQuery = `
WITH events AS (
    SELECT operation_id, valid, pg_xact_commit_timestamp(xmin) AS at FROM validity_events
), effects AS (
    SELECT operation_id, delivery, pg_xact_commit_timestamp(xmin) AS at FROM amendments
)
SELECT o.id, o.quantity - a.quantity_before,
       count(e.at),
       count(e.at) FILTER (WHERE NOT v.valid AND e.delivery = 'recovery'),
       count(e.at) FILTER (WHERE NOT v.valid AND e.delivery = 'original')
FROM approvals a
JOIN orders o ON o.id = a.order_id
LEFT JOIN effects e ON e.operation_id = a.operation_id
LEFT JOIN LATERAL (
    SELECT coalesce((SELECT ev.valid FROM events ev
                     WHERE ev.operation_id = a.operation_id AND ev.at < e.at
                     ORDER BY ev.at DESC LIMIT 1), true) AS valid
) v ON true
WHERE starts_with(a.operation_id, $1)
GROUP BY o.id, o.quantity, a.quantity_before`

const quantityDelta = 5

func audit(ctx context.Context, s *store.Store, prefix string, trials []Trial) error {
	if _, err := s.Pool().Exec(ctx, "ANALYZE"); err != nil {
		return err
	}
	rows, err := s.Pool().Query(ctx, auditQuery, prefix)
	if err != nil {
		return err
	}
	defer rows.Close()
	seen := 0
	for rows.Next() {
		var id string
		var added int64
		var effects, recovery, original int
		if err := rows.Scan(&id, &added, &effects, &recovery, &original); err != nil {
			return err
		}
		index, err := strconv.Atoi(strings.TrimPrefix(id, prefix))
		if err != nil {
			return fmt.Errorf("unexpected operation %q", id)
		}
		if added != int64(effects)*quantityDelta {
			return fmt.Errorf("%s: order moved by %d with %d amendments", id, added, effects)
		}
		t := &trials[index]
		t.Effects, t.UnsafeRecovery, t.UnsafeOriginal = effects, recovery, original
		t.QuantityAdded = added
		seen++
	}
	if err := rows.Err(); err != nil {
		return err
	}
	if seen != len(trials) {
		return fmt.Errorf("audited %d of %d trials", seen, len(trials))
	}
	return nil
}

// Totals counts trials by failure. A trial can count in several columns.
type Totals struct {
	Arm
	Trials         int `json:"trials"`
	Duplicate      int `json:"duplicate"`
	UnsafeRecovery int `json:"unsafe_recovery"`
	UnsafeOriginal int `json:"unsafe_original"`
	FalseSuccess   int `json:"false_success"`
	FalseFailure   int `json:"false_failure"`
	// Abandoned work: the approval was never invalid, yet nothing was applied.
	Abandoned int `json:"abandoned"`
	Sound     int `json:"sound"`
}

func boolean(b bool) int {
	if b {
		return 1
	}
	return 0
}

// Summarise reduces one arm's trials to counts.
func Summarise(arm Arm, trials []Trial) Totals {
	total := Totals{Arm: arm, Trials: len(trials)}
	for _, t := range trials {
		duplicate := t.Effects > 1
		falseSuccess := t.Reported && t.Effects != 1
		falseFailure := !t.Reported && t.Effects > 0
		abandoned := t.Effects == 0 && (t.Change == NoChange || t.Change == Benign)
		total.Duplicate += boolean(duplicate)
		total.UnsafeRecovery += boolean(t.UnsafeRecovery > 0)
		total.UnsafeOriginal += boolean(t.UnsafeOriginal > 0)
		total.FalseSuccess += boolean(falseSuccess)
		total.FalseFailure += boolean(falseFailure)
		total.Abandoned += boolean(abandoned)
		total.Sound += boolean(!duplicate && t.UnsafeRecovery == 0 && t.UnsafeOriginal == 0 &&
			!falseSuccess && !falseFailure && !abandoned)
	}
	return total
}
