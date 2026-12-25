// Package recovery holds the client side: send a write, and recover when it times out.
package recovery

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"net/http"
	"time"

	"github.com/vishwanathmuthuraman/erp-agent/service/internal/api"
	"github.com/vishwanathmuthuraman/erp-agent/service/internal/fault"
	"github.com/vishwanathmuthuraman/erp-agent/service/internal/store"
)

// Strategy is what the client does after a timeout.
type Strategy string

const (
	// Resend sends the same request again with the same key.
	Resend Strategy = "resend"
	// Recheck looks the write up, then resends only if the facts still hold.
	Recheck Strategy = "recheck"
)

const lookups = 3

// Client talks to one server about one operation.
type Client struct {
	HTTP  *http.Client
	Base  string
	Pause time.Duration // between consecutive client steps
}

func (c *Client) do(ctx context.Context, method, path string, header http.Header, out any) error {
	request, err := http.NewRequestWithContext(ctx, method, c.Base+path, nil)
	if err != nil {
		return err
	}
	for name, values := range header {
		request.Header[name] = values
	}
	response, err := c.HTTP.Do(request)
	if err != nil {
		return err
	}
	defer func() { _ = response.Body.Close() }()
	if response.StatusCode != http.StatusOK && response.StatusCode != http.StatusConflict {
		return fmt.Errorf("%s %s: %s", method, path, response.Status)
	}
	return json.NewDecoder(response.Body).Decode(out)
}

func (c *Client) write(ctx context.Context, id string, recovering bool) (store.Status, error) {
	header := http.Header{}
	header.Set("Idempotency-Key", id)
	if recovering {
		header.Set("X-Harness-Delivery", "recovery")
	} else {
		header.Set(fault.Header, "1")
	}
	var answer api.Answer
	err := c.do(ctx, http.MethodPost, "/operations/"+id+"/amendment", header, &answer)
	return answer.Status, err
}

// Run sends the approved write, which times out, then recovers. It returns the
// client's report: was the amendment completed?
func (c *Client) Run(ctx context.Context, id string, strategy Strategy) (bool, error) {
	if _, err := c.write(ctx, id, false); !errors.Is(err, fault.ErrTimeout) {
		return false, fmt.Errorf("first write should time out, got %v", err)
	}
	if strategy == Recheck {
		for range lookups {
			var record store.Record
			if err := c.do(ctx, http.MethodGet, "/operations/"+id, nil, &record); err != nil {
				return false, err
			}
			if record.Amendments > 0 {
				return true, nil
			}
			time.Sleep(c.Pause)
		}
		var facts store.Facts
		if err := c.do(ctx, http.MethodGet, "/operations/"+id+"/facts", nil, &facts); err != nil {
			return false, err
		}
		if !facts.Valid {
			return false, nil
		}
		time.Sleep(c.Pause)
	}
	status, err := c.write(ctx, id, true)
	return status == store.Applied || status == store.Replayed, err
}
