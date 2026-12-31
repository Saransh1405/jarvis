package proxy

import (
	"fmt"
	"io"
	"net/http"
	"net/http/httptest"
	"testing"
	"time"

	"github.com/gin-gonic/gin"
)

// A group chat's stream lasts longer than one answer may take.
func TestStreamOutlastsTheServersWriteLimit(t *testing.T) {
	gin.SetMode(gin.TestMode)
	backend := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) {
		for i := range 4 {
			fmt.Fprintf(w, "data: %d\n\n", i)
			w.(http.Flusher).Flush()
			time.Sleep(100 * time.Millisecond)
		}
	}))
	defer backend.Close()

	engine := gin.New()
	engine.POST("/stream", func(c *gin.Context) { NewClient(backend.URL).ForwardStream(c, "/") })
	front := httptest.NewUnstartedServer(engine)
	front.Config.WriteTimeout = 150 * time.Millisecond
	front.Start()
	defer front.Close()

	resp, err := http.Post(front.URL+"/stream", "application/json", nil)
	if err != nil {
		t.Fatal(err)
	}
	defer resp.Body.Close()
	body, err := io.ReadAll(resp.Body)
	if want := "data: 0\n\ndata: 1\n\ndata: 2\n\ndata: 3\n\n"; err != nil || string(body) != want {
		t.Fatalf("got %q, %v", body, err)
	}
}
