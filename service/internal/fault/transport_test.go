package fault

import (
	"errors"
	"net/http"
	"net/http/httptest"
	"sync/atomic"
	"testing"
	"time"
)

func TestFaultsHideWhatHappened(t *testing.T) {
	for kind, want := range map[Kind]int32{ReplyLost: 1, RequestLost: 0, Delayed: 1} {
		t.Run(string(kind), func(t *testing.T) {
			var received atomic.Int32
			server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
				if r.Header.Get(Header) != "" {
					t.Error("the fault marker reached the server")
				}
				received.Add(1)
			}))
			defer server.Close()
			transport := &Transport{Base: http.DefaultTransport, Kind: kind,
				Delay: 60 * time.Millisecond, Timeout: 5 * time.Millisecond}
			client := &http.Client{Transport: transport}

			request, _ := http.NewRequest(http.MethodPost, server.URL, nil)
			request.Header.Set(Header, "1")
			if _, err := client.Do(request); !errors.Is(err, ErrTimeout) {
				t.Fatalf("got %v, want a timeout", err)
			}
			if kind == Delayed && received.Load() != 0 {
				t.Fatal("a delayed request arrived before the client gave up")
			}
			if err := transport.Wait(); err != nil {
				t.Fatal(err)
			}
			if received.Load() != want {
				t.Fatalf("server received %d requests, want %d", received.Load(), want)
			}
		})
	}
}

func TestUnmarkedRequestsPassThrough(t *testing.T) {
	server := httptest.NewServer(http.NotFoundHandler())
	defer server.Close()
	client := &http.Client{Transport: &Transport{Base: http.DefaultTransport, Kind: RequestLost}}
	response, err := client.Get(server.URL)
	if err != nil {
		t.Fatal(err)
	}
	defer func() { _ = response.Body.Close() }()
	if response.StatusCode != http.StatusNotFound {
		t.Fatalf("got %s", response.Status)
	}
}

func TestFailedLateDeliveryIsReported(t *testing.T) {
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) {
		w.WriteHeader(http.StatusInternalServerError)
	}))
	defer server.Close()
	transport := &Transport{Base: http.DefaultTransport, Kind: ReplyLost, Timeout: time.Millisecond}
	request, _ := http.NewRequest(http.MethodPost, server.URL, nil)
	request.Header.Set(Header, "1")
	_, _ = (&http.Client{Transport: transport}).Do(request)
	if transport.Wait() == nil {
		t.Fatal("a server error on a late delivery was swallowed")
	}
}
