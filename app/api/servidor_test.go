package api

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"log/slog"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"sync"
	"testing"
	"time"

	"voltrix/inventario/app/business/domain"
	"voltrix/inventario/app/business/services"
)

var logSilencioso = slog.New(slog.DiscardHandler)

// baseFalsa es un doble de prueba del puerto services.VerificadorBaseDatos.
type baseFalsa struct{ err error }

func (b baseFalsa) Verificar(context.Context) error { return b.err }

type verificadorFunc func(context.Context) error

func (f verificadorFunc) Verificar(ctx context.Context) error { return f(ctx) }

// contrato es docs/openapi.yaml: los POST de demostración leen sus ejemplos.
func contrato(t *testing.T) []byte {
	t.Helper()
	datos, err := os.ReadFile(filepath.Join("..", "..", "docs", "openapi.yaml"))
	if err != nil {
		t.Fatal(err)
	}
	return datos
}

// nuevoServidor arma la API sobre dobles: la base de /health y el repositorio del catálogo.
func nuevoServidor(t *testing.T, errBase error, catalogo *catalogoFalso) http.Handler {
	t.Helper()
	if catalogo == nil {
		catalogo = &catalogoFalso{}
	}
	h, err := Nuevo(Dependencias{
		Salud:           services.NuevaSalud(baseFalsa{err: errBase}),
		Catalogo:        services.NuevoCatalogo(catalogo),
		Contrato:        contrato(t),
		Version:         "prueba",
		MaxConcurrentes: 2,
		Log:             logSilencioso,
	})
	if err != nil {
		t.Fatal(err)
	}
	return h
}

func pedir(h http.Handler, metodo, ruta string, cuerpo string, cabeceras ...string) *httptest.ResponseRecorder {
	r := httptest.NewRequest(metodo, ruta, strings.NewReader(cuerpo))
	for i := 0; i+1 < len(cabeceras); i += 2 {
		r.Header.Set(cabeceras[i], cabeceras[i+1])
	}
	w := httptest.NewRecorder()
	h.ServeHTTP(w, r)
	return w
}

func decodificar[T any](t *testing.T, w *httptest.ResponseRecorder) T {
	t.Helper()
	var valor T
	if err := json.Unmarshal(w.Body.Bytes(), &valor); err != nil {
		t.Fatalf("respuesta no es JSON: %v: %s", err, w.Body)
	}
	return valor
}

func TestSaludDisponible(t *testing.T) {
	w := pedir(nuevoServidor(t, nil, nil), "GET", "/health", "")
	salud := decodificar[respuestaSalud](t, w)
	if w.Code != http.StatusOK || salud.Estado != "disponible" || salud.BaseDatos != "ok" || salud.Version != "prueba" ||
		!strings.Contains(w.Body.String(), `"tiempoActivoSeg":`) || salud.TiempoActivoSeg < 0 {
		t.Fatalf("HTTP %d %+v", w.Code, salud)
	}
}

func TestSaludSinBaseDatos(t *testing.T) {
	w := pedir(nuevoServidor(t, domain.NoDisponible(errors.New("conexión rechazada")), nil), "GET", "/health", "")
	salud := decodificar[respuestaSalud](t, w)
	if w.Code != http.StatusServiceUnavailable || salud.Estado != "no_disponible" || salud.BaseDatos != "error" {
		t.Fatalf("HTTP %d %+v", w.Code, salud)
	}
}

func TestLimiteDeEsperaDePostgreSQL(t *testing.T) {
	verificador := verificadorFunc(func(ctx context.Context) error {
		limite, ok := ctx.Deadline()
		if !ok || time.Until(limite) > time.Second {
			t.Fatalf("se esperaba un límite de un segundo: %v, %v", limite, ok)
		}
		<-ctx.Done()
		return ctx.Err()
	})
	h, err := Nuevo(Dependencias{
		Salud:           services.NuevaSalud(verificador),
		Contrato:        contrato(t),
		MaxConcurrentes: 1,
		Log:             logSilencioso,
	})
	if err != nil {
		t.Fatal(err)
	}
	salud := pedir(h, "GET", "/health", "")
	estado := decodificar[respuestaSalud](t, salud)
	if salud.Code != http.StatusServiceUnavailable || estado.Estado != "no_disponible" || estado.BaseDatos != "error" {
		t.Fatalf("salud con tiempo agotado: HTTP %d %+v", salud.Code, estado)
	}
	w := pedir(h, "GET", "/activos", "")
	if cuerpo := decodificar[cuerpoError](t, w); w.Code != http.StatusServiceUnavailable || cuerpo.Codigo != "NO_DISPONIBLE" {
		t.Fatalf("operación con tiempo agotado: HTTP %d %+v", w.Code, cuerpo)
	}
}

func TestOperacionesConPostgreSQLCaidoYRecuperado(t *testing.T) {
	errBase := errors.New("falló SELECT 1")
	h, err := Nuevo(Dependencias{
		Salud:           services.NuevaSalud(verificadorFunc(func(context.Context) error { return errBase })),
		Catalogo:        services.NuevoCatalogo(&catalogoFalso{}),
		Contrato:        contrato(t),
		MaxConcurrentes: 1,
		Log:             logSilencioso,
	})
	if err != nil {
		t.Fatal(err)
	}
	for _, caso := range []struct{ metodo, ruta string }{
		{"GET", "/plantas"}, {"GET", "/plantas/PL-001"},
		{"GET", "/activos"}, {"GET", "/activos/PL-001-PS-07"},
		{"POST", "/plantas"}, {"POST", "/activos"}, {"POST", "/activos/consulta"},
		{"POST", "/activos/actualizaciones-estado"},
	} {
		w := pedir(h, caso.metodo, caso.ruta, `{}`)
		cuerpo := decodificar[cuerpoError](t, w)
		if w.Code != http.StatusServiceUnavailable || cuerpo.Codigo != "NO_DISPONIBLE" ||
			strings.Contains(w.Body.String(), "SELECT") || cuerpo.RequestID != w.Header().Get("X-Request-Id") {
			t.Errorf("%s %s: HTTP %d %s", caso.metodo, caso.ruta, w.Code, w.Body)
		}
	}
	errBase = nil
	for _, ruta := range []string{"/health", "/activos"} {
		if w := pedir(h, "GET", ruta, ""); w.Code != http.StatusOK {
			t.Errorf("después de recuperar la BD: %s HTTP %d %s", ruta, w.Code, w.Body)
		}
	}
}

func TestContratoPublicado(t *testing.T) {
	w := pedir(nuevoServidor(t, nil, nil), "GET", "/openapi.yaml", "")
	if w.Code != http.StatusOK || w.Body.String() != string(contrato(t)) || w.Header().Get("Content-Type") != "application/yaml" {
		t.Fatalf("HTTP %d %q", w.Code, w.Body)
	}
}

func TestRutaDesconocida(t *testing.T) {
	w := pedir(nuevoServidor(t, nil, nil), "GET", "/no-existe", "")
	cuerpo := decodificar[cuerpoError](t, w)
	if w.Code != http.StatusNotFound || cuerpo.Codigo != "NO_ENCONTRADO" || cuerpo.RequestID != w.Header().Get("X-Request-Id") {
		t.Fatalf("HTTP %d %+v", w.Code, cuerpo)
	}
}

func TestRequestID(t *testing.T) {
	servidor := nuevoServidor(t, nil, nil)
	generado := pedir(servidor, "GET", "/health", "").Header().Get("X-Request-Id")
	if !formatoUUID.MatchString(generado) || generado[14] != '4' {
		t.Fatalf("se esperaba un UUID v4, se obtuvo %q", generado)
	}

	propio := "2e7a4c9b-6d1f-4b8e-a3c5-7f0d2b9e4a1c"
	if id := pedir(servidor, "GET", "/health", "", "X-Request-Id", propio).Header().Get("X-Request-Id"); id != propio {
		t.Fatalf("debe reutilizar el X-Request-Id del consumidor, devolvió %q", id)
	}
	if id := pedir(servidor, "GET", "/health", "", "X-Request-Id", "inyección\n").Header().Get("X-Request-Id"); id == "inyección\n" || !formatoUUID.MatchString(id) {
		t.Fatalf("un X-Request-Id inválido debe reemplazarse, devolvió %q", id)
	}
}

func TestControlDeAdmision(t *testing.T) {
	ocupado, liberar := make(chan struct{}, 1), make(chan struct{})
	llamadas := make(chan struct{}, 3)
	verificador := verificadorFunc(func(context.Context) error {
		llamadas <- struct{}{}
		return nil
	})
	lento := http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Path == "/lento" {
			ocupado <- struct{}{}
			<-liberar
		}
		w.WriteHeader(http.StatusNoContent)
	})
	h := asignarRequestID(controlarAdmision(
		requerirBaseDatos(lento, services.NuevaSalud(verificador)), 1, rutasSinAdmision,
	))

	var espera sync.WaitGroup
	espera.Add(1)
	go func() {
		defer espera.Done()
		pedir(h, "GET", "/lento", "")
	}()
	terminar := sync.OnceFunc(func() {
		close(liberar)
		espera.Wait()
	})
	t.Cleanup(terminar)
	select {
	case <-ocupado: // la única plaza está tomada
	case <-time.After(time.Second):
		t.Fatal("la primera petición no ocupó el cupo")
	}

	pedirDuranteOcupacion := func(ruta string) *httptest.ResponseRecorder {
		resultado := make(chan *httptest.ResponseRecorder, 1)
		go func() { resultado <- pedir(h, "GET", ruta, "") }()
		select {
		case w := <-resultado:
			return w
		case <-time.After(time.Second):
			t.Fatalf("%s no respondió mientras la admisión estaba ocupada", ruta)
			return nil
		}
	}
	w := pedirDuranteOcupacion("/otra")
	cuerpo := decodificar[cuerpoError](t, w)
	if w.Code != http.StatusTooManyRequests || w.Header().Get("Retry-After") != "1" ||
		w.Header().Get("Content-Type") != "application/json" || cuerpo.Codigo != "SOBRECARGA" ||
		!formatoUUID.MatchString(cuerpo.RequestID) || cuerpo.RequestID != w.Header().Get("X-Request-Id") || len(llamadas) != 1 {
		t.Fatalf("sin cupo: HTTP %d %+v", w.Code, cuerpo)
	}
	if w := pedirDuranteOcupacion("/health"); w.Code != http.StatusNoContent {
		t.Fatalf("/health no pasa por la admisión: HTTP %d", w.Code)
	}

	terminar()
	if w := pedir(h, "GET", "/otra", ""); w.Code != http.StatusNoContent {
		t.Fatalf("con cupo libre: HTTP %d", w.Code)
	}
}

func TestLogPorPeticion(t *testing.T) {
	var registros bytes.Buffer
	logger := slog.New(slog.NewJSONHandler(&registros, nil))
	id := "2e7a4c9b-6d1f-4b8e-a3c5-7f0d2b9e4a1c"
	h, err := Nuevo(Dependencias{
		Salud:           services.NuevaSalud(baseFalsa{}),
		Contrato:        contrato(t),
		Version:         "prueba",
		MaxConcurrentes: 1,
		Log:             logger,
	})
	if err != nil {
		t.Fatal(err)
	}
	for _, caso := range []struct{ cabecera, equipo string }{
		{"equipo-7", "equipo-7"}, {"equipo-8", "desconocido"}, {"", "desconocido"},
	} {
		registros.Reset()
		w := pedir(h, "GET", "/health", "", "X-Equipo-Consumidor", caso.cabecera, "X-Request-Id", id)
		var log struct {
			Metodo     string   `json:"metodo"`
			Ruta       string   `json:"ruta"`
			Estado     int      `json:"estado"`
			DuracionMs *float64 `json:"duracionMs"`
			RequestID  string   `json:"requestId"`
			Equipo     string   `json:"equipo"`
		}
		if err := json.Unmarshal(registros.Bytes(), &log); err != nil {
			t.Fatalf("se esperaba una línea JSON: %v: %s", err, &registros)
		}
		if w.Code != http.StatusOK || w.Header().Get("X-Request-Id") != id || log.Ruta != "/health" ||
			log.Metodo != "GET" || log.Estado != w.Code || log.DuracionMs == nil || *log.DuracionMs < 0 ||
			log.Equipo != caso.equipo || log.RequestID != id {
			t.Errorf("cabecera %q: HTTP %d %s", caso.cabecera, w.Code, &registros)
		}
	}
}

func TestPanicRespondeErrorInterno(t *testing.T) {
	falla := http.HandlerFunc(func(http.ResponseWriter, *http.Request) { panic("falla inesperada") })
	w := pedir(asignarRequestID(recuperarPanico(falla, logSilencioso)), "GET", "/", "")
	cuerpo := decodificar[cuerpoError](t, w)
	if w.Code != http.StatusInternalServerError || cuerpo.Codigo != "ERROR_INTERNO" || strings.Contains(cuerpo.Mensaje, "falla") {
		t.Fatalf("HTTP %d %+v", w.Code, cuerpo)
	}
}

func TestResponderError(t *testing.T) {
	for _, caso := range []struct {
		err     error
		status  int
		codigo  string
		mensaje string
	}{
		{domain.Invalido("Falta el campo tipo", domain.Detalle{Campo: "tipo", Problema: "obligatorio"}),
			400, "SOLICITUD_INVALIDA", "Falta el campo tipo"},
		{&domain.Error{Categoria: domain.ErrSolicitudInvalida, Codigo: "LOTE_FUERA_DE_RANGO", Mensaje: "De 1 a 100 cambios"},
			400, "LOTE_FUERA_DE_RANGO", "De 1 a 100 cambios"},
		{domain.NoEncontrado(""), 404, "NO_ENCONTRADO", "El recurso no existe."},
		{domain.Duplicado("El activo ya existe"), 409, "DUPLICADO", "El activo ya existe"},
		{&domain.Error{Categoria: domain.ErrPlantaDesconocida}, 422, "PLANTA_DESCONOCIDA", "La planta indicada no existe."},
		{domain.NoDisponible(errors.New("dial tcp: refused")), 503, "NO_DISPONIBLE", "No hay conexión con la base de datos."},
		{errors.New("detalle técnico interno"), 500, "ERROR_INTERNO", "Ocurrió un error inesperado."},
		{&domain.Error{Codigo: "código interno", Mensaje: "sin categoría", Detalles: []domain.Detalle{{Campo: "SQL"}}},
			500, "ERROR_INTERNO", "Ocurrió un error inesperado."},
	} {
		h := asignarRequestID(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
			ResponderError(w, r, caso.err)
		}))
		w := pedir(h, "GET", "/", "")
		cuerpo := decodificar[cuerpoError](t, w)
		if w.Code != caso.status || cuerpo.Codigo != caso.codigo || cuerpo.Mensaje != caso.mensaje ||
			w.Header().Get("Content-Type") != "application/json" || !formatoUUID.MatchString(cuerpo.RequestID) ||
			cuerpo.RequestID != w.Header().Get("X-Request-Id") ||
			(caso.status >= 500 && len(cuerpo.Detalles) != 0) {
			t.Errorf("%v: HTTP %d %+v", caso.err, w.Code, cuerpo)
		}
	}
}

func TestLeerJSON(t *testing.T) {
	type entrada struct {
		Nombre string `json:"nombre"`
	}
	leer := func(cuerpo string) (entrada, error) {
		var destino entrada
		err := LeerJSON(httptest.NewRecorder(), httptest.NewRequest("POST", "/", strings.NewReader(cuerpo)), &destino)
		return destino, err
	}

	if valor, err := leer(`{"nombre":"panel"}`); err != nil || valor.Nombre != "panel" {
		t.Fatalf("JSON válido: %+v, %v", valor, err)
	}
	for _, cuerpo := range []string{
		`{"nombre":"panel","extra":1}`, // campo desconocido
		`{"nombre":"panel"}{}`,         // contenido sobrante
		`{"nombre":`,                   // JSON incompleto
		`{"nombre":"` + strings.Repeat("a", TamanoMaximoCuerpo) + `"}`,
	} {
		if _, err := leer(cuerpo); !errors.Is(err, domain.ErrSolicitudInvalida) {
			t.Errorf("cuerpo de %d bytes: se esperaba SolicitudInvalida, se obtuvo %v", len(cuerpo), err)
		}
	}
}
