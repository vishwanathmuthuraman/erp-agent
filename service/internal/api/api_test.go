package api

import (
	"net/http/httptest"
	"strings"
	"testing"

	"github.com/vishwanathmuthuraman/erp-agent/service/internal/pgtemp"
	"github.com/vishwanathmuthuraman/erp-agent/service/internal/store"
)

func TestHTTPContract(t *testing.T) {
	ctx := t.Context()
	cluster, err := pgtemp.Start(ctx, 4)
	if err != nil {
		t.Fatal(err)
	}
	defer func() {
		if err := cluster.Stop(); err != nil {
			t.Error(err)
		}
	}()
	s := store.New(cluster.Pool)
	if err := s.Migrate(ctx); err != nil {
		t.Fatal(err)
	}
	for _, id := range []string{"good", "held"} {
		if err := s.Seed(ctx, id); err != nil {
			t.Fatal(err)
		}
	}
	if err := s.Change(ctx, "held", store.SupplierHold, false); err != nil {
		t.Fatal(err)
	}
	handler := Handler(s, store.CommitOrClose)
	for _, c := range []struct {
		name, method, path, key string
		code                    int
		body                    string
	}{
		{"missing key", "POST", "/operations/good/amendment", "", 400, "bad Idempotency-Key"},
		{"long key", "POST", "/operations/good/amendment", strings.Repeat("k", 101), 400, "bad"},
		{"first write", "POST", "/operations/good/amendment", "k1", 200, `"applied"`},
		{"replay", "POST", "/operations/good/amendment", "k1", 200, `"replayed"`},
		{"refusal", "POST", "/operations/held/amendment", "k2", 409, `"refused"`},
		{"read back", "GET", "/operations/held", "", 200, `{"amendments":0,"closed":true}`},
		{"facts", "GET", "/operations/held/facts", "", 200, `"valid":false`},
		{"unknown facts", "GET", "/operations/none/facts", "", 404, "not found"},
		// k1 already belongs to another operation; the detail must not leak.
		{"stolen key", "POST", "/operations/held/amendment", "k1", 500, "internal error"},
	} {
		request := httptest.NewRequest(c.method, c.path, nil)
		if c.key != "" {
			request.Header.Set("Idempotency-Key", c.key)
		}
		recorder := httptest.NewRecorder()
		handler.ServeHTTP(recorder, request)
		if recorder.Code != c.code || !strings.Contains(recorder.Body.String(), c.body) {
			t.Errorf("%s: got %d %s, want %d containing %s",
				c.name, recorder.Code, strings.TrimSpace(recorder.Body.String()), c.code, c.body)
		}
	}
}
