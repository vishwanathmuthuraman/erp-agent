// Package fault makes a chosen HTTP request time out in one of three real ways.
package fault

import (
	"errors"
	"io"
	"net/http"
	"sync"
	"time"
)

// ErrTimeout is all the client learns, whichever fault occurred.
var ErrTimeout = errors.New("timeout: no response received")

// Kind is the true fate of a request that times out.
type Kind string

const (
	// ReplyLost delivers the request and discards the reply.
	ReplyLost Kind = "reply_lost"
	// RequestLost never delivers the request.
	RequestLost Kind = "request_lost"
	// Delayed delivers the request after the client has stopped waiting.
	Delayed Kind = "delayed"
)

// Kinds lists every fault.
var Kinds = []Kind{ReplyLost, RequestLost, Delayed}

// Transport injects a fault into requests marked with Header and passes on the rest.
type Transport struct {
	Base    http.RoundTripper
	Kind    Kind
	Delay   time.Duration // for Delayed
	Timeout time.Duration // how long the client waits before giving up

	pending sync.WaitGroup
	mu      sync.Mutex
	failure error
}

// Header marks a request whose outcome the client must not learn. It is removed
// before the request is sent.
const Header = "X-Harness-Fault"

func (t *Transport) deliver(r *http.Request) {
	response, err := t.Base.RoundTrip(r)
	if err == nil {
		_, err = io.Copy(io.Discard, response.Body)
		err = errors.Join(err, response.Body.Close())
		if response.StatusCode >= http.StatusInternalServerError {
			err = errors.Join(err, errors.New("late delivery failed: "+response.Status))
		}
	}
	if err != nil {
		t.mu.Lock()
		t.failure = errors.Join(t.failure, err)
		t.mu.Unlock()
	}
}

// RoundTrip implements http.RoundTripper.
func (t *Transport) RoundTrip(r *http.Request) (*http.Response, error) {
	if r.Header.Get(Header) == "" {
		return t.Base.RoundTrip(r)
	}
	r = r.Clone(r.Context())
	r.Header.Del(Header)
	switch t.Kind {
	case RequestLost:
	case ReplyLost, Delayed:
		t.pending.Go(func() {
			if t.Kind == Delayed {
				time.Sleep(t.Delay)
			}
			t.deliver(r)
		})
	default:
		return nil, errors.New("unknown fault " + string(t.Kind))
	}
	time.Sleep(t.Timeout)
	return nil, ErrTimeout
}

// Wait blocks until every delayed request has been delivered and answered.
func (t *Transport) Wait() error {
	t.pending.Wait()
	t.mu.Lock()
	defer t.mu.Unlock()
	return t.failure
}
