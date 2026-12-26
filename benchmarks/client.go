// Closed-loop HTTP/1.1 driver. Abort the run on any unexpected response.
package main

import (
	"bytes"
	"context"
	"flag"
	"fmt"
	"io"
	"log"
	"net"
	"net/http"
	"os"
	"sort"
	"sync"
	"sync/atomic"
	"syscall"
	"time"
)

func cpuTime() int64 {
	var usage syscall.Rusage
	if err := syscall.Getrusage(syscall.RUSAGE_SELF, &usage); err != nil {
		log.Fatal(err)
	}
	return usage.Utime.Nano() + usage.Stime.Nano()
}

func main() {
	url := flag.String("url", "", "loopback GraphQL URL")
	body := flag.String("body", "", "JSON request")
	want := flag.String("expected", "", "file with expected JSON response")
	clients := flag.Int("clients", 16, "concurrent requests")
	warm := flag.Duration("warm", time.Second, "unmeasured warmup")
	duration := flag.Duration("duration", 3*time.Second, "measurement window")
	countWarm := flag.Bool("count-warm", false, "include warmup count for database accounting")
	tail := flag.Bool("tail", false, "append p99 and warmup count for saturation runs")
	dedicated := flag.Bool("dedicated", false, "one prewarmed connection per client, no timed reconnects")
	flag.Parse()
	expected, err := os.ReadFile(*want)
	if err != nil {
		log.Fatal(err)
	}
	payload := []byte(*body)
	var dials atomic.Int64
	transport := &http.Transport{
		MaxIdleConnsPerHost: *clients, MaxConnsPerHost: *clients,
		DisableCompression: true,
	}
	// Count connections to make reconnects visible in the raw results.
	dial := http.DefaultTransport.(*http.Transport).DialContext
	transport.DialContext = func(ctx context.Context, network, addr string) (net.Conn, error) {
		dials.Add(1)
		return dial(ctx, network, addr)
	}
	defer transport.CloseIdleConnections()
	client := http.Client{
		Transport: transport, Timeout: 10 * time.Second,
		CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse },
	}
	if *tail {
		client.Timeout = 30 * time.Second
	}
	request := func(client *http.Client) {
		req, err := http.NewRequest("POST", *url, bytes.NewReader(payload))
		if err != nil {
			log.Fatal(err)
		}
		req.Header.Set("Content-Type", "application/json")
		req.Header.Set("Accept", "application/json")
		resp, err := client.Do(req)
		if err != nil {
			log.Fatal(err)
		}
		data, err := io.ReadAll(resp.Body)
		resp.Body.Close()
		if err != nil || resp.StatusCode != 200 || !bytes.Equal(bytes.TrimSpace(data), expected) {
			log.Fatalf("unexpected response: %v %d %.240s", err, resp.StatusCode, data)
		}
	}

	results := make([][]int64, *clients)
	dedicatedTransports := make([]*http.Transport, *clients)
	warmups := make([]int, *clients)
	var ready, done sync.WaitGroup
	ready.Add(*clients)
	done.Add(*clients)
	start := make(chan struct{})
	var deadline time.Time
	warmEnd := time.Now().Add(*warm)
	for i := 0; i < *clients; i++ {
		go func(index int) {
			defer done.Done()
			local := &client
			if *dedicated {
				t := transport.Clone()
				t.MaxConnsPerHost = 1
				t.MaxIdleConnsPerHost = 1
				c := client
				c.Transport = t
				local = &c
				dedicatedTransports[index] = t
			}
			samples := make([]int64, 0, min(16384, 262144 / *clients))
			if *tail && *clients >= 1024 {
				// Avoid overflowing the kernel's listener backlog with simultaneous dials.
				time.Sleep(time.Duration(index/64) * 4 * time.Millisecond)
				request(local)
				warmups[index]++
			}
			if *dedicated && warmups[index] == 0 {
				request(local)
				warmups[index]++
			}
			for time.Now().Before(warmEnd) {
				request(local)
				warmups[index]++
			}
			ready.Done()
			<-start
			for begin := time.Now(); begin.Before(deadline); begin = time.Now() {
				request(local)
				samples = append(samples, time.Since(begin).Nanoseconds())
			}
			results[index] = samples
		}(i)
	}
	ready.Wait()
	if *dedicated && dials.Load() != int64(*clients) {
		log.Fatalf("unexpected warmup dials: %d", dials.Load())
	}
	dials.Store(0)
	cpuBegin := cpuTime()
	begin := time.Now()
	deadline = begin.Add(*duration)
	close(start)
	done.Wait()
	elapsed := time.Since(begin)
	if *dedicated && dials.Load() != 0 {
		log.Fatalf("unexpected timed reconnects: %d", dials.Load())
	}
	cpu := cpuTime() - cpuBegin
	if *dedicated {
		for _, t := range dedicatedTransports {
			t.CloseIdleConnections()
		}
	}
	var all []int64
	for _, samples := range results {
		if len(samples) == 0 {
			log.Fatal("client received no responses")
		}
		all = append(all, samples...)
	}
	sort.Slice(all, func(i, j int) bool { return all[i] < all[j] })
	count := len(all)
	fmt.Printf("%d,%d,%d,%d,%d,%d", count, elapsed.Nanoseconds(),
		all[(count*50-1)/100], all[(count*95-1)/100], dials.Load(), cpu)
	if *tail {
		fmt.Printf(",%d", all[(count*99-1)/100])
	}
	if *countWarm || *tail {
		total := 0
		for _, n := range warmups {
			total += n
		}
		fmt.Printf(",%d", total)
	}
	fmt.Println()
}
