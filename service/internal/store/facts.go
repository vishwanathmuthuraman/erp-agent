package store

import (
	"context"
	"fmt"

	"github.com/jackc/pgx/v5"
)

// Fact names one approval fact that can change.
type Fact string

const (
	SupplierHold Fact = "supplier_hold"
	PriceChange  Fact = "price_change"
	LimitLowered Fact = "limit_lowered"
	Revocation   Fact = "approval_revoked"
	// ContactChange is the one benign change: the approval never relied on it.
	ContactChange Fact = "supplier_contact_change"
)

// Invalidating lists the changes that end an approval's validity.
var Invalidating = []Fact{SupplierHold, PriceChange, LimitLowered, Revocation}

// change maps a fact to the statement that breaks it and the one that restores it.
var changes = map[Fact][2]string{
	SupplierHold: {
		`UPDATE suppliers SET status = 'on_hold', version = version + 1 WHERE id = $1`,
		`UPDATE suppliers SET status = 'active', version = version + 1 WHERE id = $1`,
	},
	PriceChange: {
		`UPDATE prices SET unit_price_minor = unit_price_minor + 100, version = version + 1
		 WHERE supplier_id = $1`,
		`UPDATE prices SET unit_price_minor = unit_price_minor - 100, version = version + 1
		 WHERE supplier_id = $1`,
	},
	// Seeded orders sit exactly at their limit, so one unit less invalidates them.
	LimitLowered: {
		`UPDATE policies SET max_total_minor = max_total_minor - 1, version = version + 1
		 WHERE id = $1`,
		`UPDATE policies SET max_total_minor = max_total_minor + 1, version = version + 1
		 WHERE id = $1`,
	},
	Revocation: {
		`UPDATE approvals SET revoked = true, version = version + 1 WHERE operation_id = $1`,
		`UPDATE approvals SET revoked = false, version = version + 1 WHERE operation_id = $1`,
	},
	ContactChange: {
		`UPDATE suppliers SET contact_email = 'new@example.invalid', version = version + 1
		 WHERE id = $1`,
		``,
	},
}

// Seed creates one operation with rows of its own. All of its rows share one id.
func (s *Store) Seed(ctx context.Context, id string) error {
	const quantity, delta, price = 10, 5, 2_000
	batch := &pgx.Batch{}
	batch.Queue(`INSERT INTO suppliers (id, status, contact_email)
		VALUES ($1, 'active', 'orders@example.invalid')`, id)
	batch.Queue(`INSERT INTO prices (supplier_id, unit_price_minor) VALUES ($1, $2)`, id, price)
	batch.Queue(`INSERT INTO policies (id, max_total_minor) VALUES ($1, $2)`,
		id, (quantity+delta)*price)
	batch.Queue(`INSERT INTO orders (id, supplier_id, policy_id, quantity)
		VALUES ($1, $1, $1, $2)`, id, quantity)
	batch.Queue(`INSERT INTO approvals
		(operation_id, order_id, quantity_before, quantity_delta, unit_price_minor)
		VALUES ($1, $1, $2, $3, $4)`, id, quantity, delta, price)
	return pgx.BeginFunc(ctx, s.pool, func(tx pgx.Tx) error {
		return tx.SendBatch(ctx, batch).Close()
	})
}

// Change breaks (or, with undo, restores) one fact of a seeded operation and records
// the approval's resulting validity in the same transaction.
func (s *Store) Change(ctx context.Context, id string, fact Fact, undo bool) error {
	statements, known := changes[fact]
	statement := statements[0]
	if undo {
		statement = statements[1]
	}
	if !known || statement == "" {
		return fmt.Errorf("cannot change %q (undo %t)", fact, undo)
	}
	return pgx.BeginFunc(ctx, s.pool, func(tx pgx.Tx) error {
		if _, err := tx.Exec(ctx, statement, id); err != nil {
			return err
		}
		_, err := tx.Exec(ctx,
			`INSERT INTO validity_events (operation_id, valid) VALUES ($1, $2)`,
			id, undo || fact == ContactChange)
		return err
	})
}
