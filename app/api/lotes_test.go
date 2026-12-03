package api

import (
	"context"
	"encoding/json"
	"fmt"
	"net/http"
	"slices"
	"strings"
	"sync"
	"testing"
	"time"

	"voltrix/inventario/app/business/domain"
	"voltrix/inventario/app/business/services"
)

type lotesFalso struct {
	mu        sync.Mutex
	cambios   []domain.Cambio
	activos   map[string]domain.Activo
	consultas int
}

// BuscarActivos devuelve los activos conocidos en orden inverso al pedido, como podría hacerlo
// PostgreSQL con WHERE id = ANY($1): el orden de la respuesta lo fija el caso de uso.
func (f *lotesFalso) BuscarActivos(_ context.Context, ids []string) ([]domain.Activo, error) {
	f.mu.Lock()
	defer f.mu.Unlock()
	f.consultas++
	var encontrados []domain.Activo
	for _, id := range slices.Backward(ids) {
		if a, ok := f.activos[id]; ok {
			encontrados = append(encontrados, a)
		}
	}
	return encontrados, nil
}

func (f *lotesFalso) AplicarCambio(_ context.Context, cambio domain.Cambio) (domain.ResultadoCambio, error) {
	f.mu.Lock()
	defer f.mu.Unlock()
	f.cambios = append(f.cambios, cambio)
	if cambio.ID == "inexistente" {
		return domain.ResultadoCambio{ID: cambio.ID, Resultado: domain.ResultadoDesconocido}, nil
	}
	return domain.ResultadoCambio{
		ID: cambio.ID, Resultado: domain.ResultadoActualizado,
		EstadoVigente: cambio.Estado, ActualizadoEn: &cambio.ActualizadoEn,
	}, nil
}

func TestActualizarEstadosHTTP(t *testing.T) {
	repo := &lotesFalso{}
	h, err := Nuevo(Dependencias{
		Salud:           services.NuevaSalud(baseFalsa{}),
		Lotes:           services.NuevoLotes(repo, 4),
		Contrato:        contrato(t),
		MaxConcurrentes: 4,
		Log:             logSilencioso,
	})
	if err != nil {
		t.Fatal(err)
	}
	const ruta = "/activos/actualizaciones-estado"
	const valido = `{"id":"activo-1","estado":"fuera_de_servicio","actualizadoEn":"2026-11-29T09:00:00-05:00"}`
	lote := func(items ...string) string { return `{"cambios":[` + strings.Join(items, ",") + `]}` }

	elementos := make([]string, 101)
	elementos[0] = valido
	for i := 1; i < len(elementos); i++ {
		elementos[i] = strings.Replace(valido, "activo-1", fmt.Sprintf("activo-%d", i+1), 1)
	}
	for _, caso := range []struct {
		nombre, cuerpo, codigo string
	}{
		{"vacío", lote(), domain.CodigoLoteFueraDeRango},
		{"excede máximo", lote(elementos...), domain.CodigoLoteFueraDeRango},
		{"duplicado", lote(valido, valido), domain.CodigoIDsRepetidos},
		{"sin zona", lote(valido, `{"id":"activo-2","estado":"operativo","actualizadoEn":"2026-11-29T14:00:00"}`), "SOLICITUD_INVALIDA"},
		{"zona inválida", lote(strings.Replace(valido, "-05:00", "+24:00", 1)), "SOLICITUD_INVALIDA"},
		{"fecha ausente", lote(`{"id":"activo-2","estado":"operativo"}`), "SOLICITUD_INVALIDA"},
		{"enum", lote(strings.Replace(valido, "fuera_de_servicio", "roto", 1)), "SOLICITUD_INVALIDA"},
		{"origen nulo", lote(strings.TrimSuffix(valido, "}") + `,"origen":null}`), "SOLICITUD_INVALIDA"},
		{"extra en cambio", lote(strings.TrimSuffix(valido, "}") + `,"extra":true}`), "SOLICITUD_INVALIDA"},
		{"extra en lote", strings.TrimSuffix(lote(valido), "}") + `,"extra":true}`, "SOLICITUD_INVALIDA"},
		{"lote ausente", `{}`, "SOLICITUD_INVALIDA"},
		{"sobrante", lote(valido) + `]`, "SOLICITUD_INVALIDA"},
	} {
		t.Run(caso.nombre, func(t *testing.T) {
			r := pedir(h, http.MethodPost, ruta, caso.cuerpo)
			cuerpo := decodificar[cuerpoError](t, r)
			if r.Code != http.StatusBadRequest || cuerpo.Codigo != caso.codigo || len(repo.cambios) != 0 {
				t.Fatalf("respuesta = %d %s, escrituras = %d", r.Code, r.Body, len(repo.cambios))
			}
		})
	}

	desconocido := strings.Replace(valido, "activo-1", "inexistente", 1)
	r := pedir(h, http.MethodPost, ruta, lote(desconocido, valido))
	respuesta := decodificar[resultadoLoteDTO](t, r)
	if r.Code != http.StatusOK || r.Header().Get("X-Inventario-Demo") != "" ||
		respuesta.Workers != 1 || respuesta.DuracionMs < 0 || len(respuesta.Resultados) != 2 ||
		len(respuesta.Resumen) != len(domain.Resultados) || respuesta.Resumen["actualizado"] != 1 || respuesta.Resumen["desconocido"] != 1 {
		t.Fatalf("respuesta = %d %s", r.Code, r.Body)
	}
	resultados := decodificar[struct {
		Resultados []map[string]json.RawMessage
	}](t, r).Resultados
	if len(resultados[0]) != 2 || respuesta.Resultados[0].ID != "inexistente" ||
		respuesta.Resultados[0].Resultado != domain.ResultadoDesconocido ||
		respuesta.Resultados[1] != (resultadoCambioDTO{"activo-1", "actualizado", "fuera_de_servicio", "2026-11-29T14:00:00Z"}) {
		t.Fatalf("resultados = %s", r.Body)
	}
	for _, cambio := range repo.cambios {
		if cambio.Origen != domain.OrigenPorDefecto {
			t.Fatalf("origen = %q", cambio.Origen)
		}
	}
	for _, cantidad := range []int{1, 100} {
		r := pedir(h, http.MethodPost, ruta, lote(elementos[:cantidad]...))
		if r.Code != http.StatusOK || len(decodificar[resultadoLoteDTO](t, r).Resultados) != cantidad {
			t.Fatalf("lote de %d: %d %s", cantidad, r.Code, r.Body)
		}
	}
}

func TestConsultarLoteHTTP(t *testing.T) {
	instalacion := time.Date(2025, 3, 14, 0, 0, 0, 0, time.UTC)
	activo := func(id, planta, tipo, estado string) domain.Activo {
		return domain.Activo{
			ID: id, PlantaID: planta, Tipo: tipo, Estado: estado, CapacidadNominalKw: 0.55,
			FechaInstalacion: &instalacion, ActualizadoEn: time.Date(2026, 11, 19, 8, 0, 0, 0, time.FixedZone("COT", -5*3600)),
		}
	}
	repo := &lotesFalso{activos: map[string]domain.Activo{
		"PL-001-PS-01": activo("PL-001-PS-01", "PL-001", "panel_solar", "operativo"),
		"PL-001-PS-02": activo("PL-001-PS-02", "PL-001", "panel_solar", "operativo"),
		"PL-001-PS-07": activo("PL-001-PS-07", "PL-001", "panel_solar", "operativo"),
		"PL-002-TB-01": activo("PL-002-TB-01", "PL-002", "turbina", "en_mantenimiento"),
	}}
	h, err := Nuevo(Dependencias{
		Salud:           services.NuevaSalud(baseFalsa{}),
		Lotes:           services.NuevoLotes(repo, 4),
		Contrato:        contrato(t),
		MaxConcurrentes: 4,
		Log:             logSilencioso,
	})
	if err != nil {
		t.Fatal(err)
	}
	const ruta = "/activos/consulta"
	consulta := func(ids ...string) string {
		datos, _ := json.Marshal(map[string][]string{"ids": ids})
		return string(datos)
	}

	t.Run("cualquier lote válido, no solo el ejemplo del contrato", func(t *testing.T) {
		// El cuerpo con el que Telemetría (Equipo 2) recibía 400 del ejemplo del primer avance.
		r := pedir(h, http.MethodPost, ruta, `{"ids": ["PL-001-PS-01", "PL-001-PS-02"]}`, "X-Equipo-Consumidor", "equipo-2")
		if r.Code != http.StatusOK || r.Header().Get("X-Inventario-Demo") != "" {
			t.Fatalf("respuesta = %d %s", r.Code, r.Body)
		}
		jsonIgual(t, r.Body.Bytes(), `{"encontrados":[
			{"id":"PL-001-PS-01","plantaId":"PL-001","tipo":"panel_solar","estado":"operativo","capacidadNominalKw":0.55,"fechaInstalacion":"2025-03-14","actualizadoEn":"2026-11-19T13:00:00Z"},
			{"id":"PL-001-PS-02","plantaId":"PL-001","tipo":"panel_solar","estado":"operativo","capacidadNominalKw":0.55,"fechaInstalacion":"2025-03-14","actualizadoEn":"2026-11-19T13:00:00Z"}
		],"desconocidos":[]}`)
	})

	t.Run("lote mixto conserva el orden pedido", func(t *testing.T) {
		r := pedir(h, http.MethodPost, ruta, consulta("PL-999-PS-01", "PL-002-TB-01", "PL-001-PS-07", "PL-998-BB-01"))
		respuesta := decodificar[struct {
			Encontrados  []activoDTO
			Desconocidos []string
		}](t, r)
		var ids []string
		for _, a := range respuesta.Encontrados {
			ids = append(ids, a.ID)
		}
		if r.Code != http.StatusOK || !slices.Equal(ids, []string{"PL-002-TB-01", "PL-001-PS-07"}) ||
			!slices.Equal(respuesta.Desconocidos, []string{"PL-999-PS-01", "PL-998-BB-01"}) {
			t.Fatalf("respuesta = %d %s", r.Code, r.Body)
		}
	})

	t.Run("todos desconocidos no es un error", func(t *testing.T) {
		r := pedir(h, http.MethodPost, ruta, consulta("PL-999-PS-01"))
		if r.Code != http.StatusOK {
			t.Fatalf("respuesta = %d %s", r.Code, r.Body)
		}
		jsonIgual(t, r.Body.Bytes(), `{"encontrados":[],"desconocidos":["PL-999-PS-01"]}`)
	})

	t.Run("límites 1 y 200", func(t *testing.T) {
		ids := make([]string, domain.MaxIDsConsulta)
		for i := range ids {
			ids[i] = fmt.Sprintf("PL-%03d-PS-%02d", i/20+1, i%20+1)
		}
		for _, cantidad := range []int{1, domain.MaxIDsConsulta} {
			r := pedir(h, http.MethodPost, ruta, consulta(ids[:cantidad]...))
			respuesta := decodificar[resultadoConsultaDTO](t, r)
			if r.Code != http.StatusOK || len(respuesta.Encontrados)+len(respuesta.Desconocidos) != cantidad {
				t.Fatalf("lote de %d: %d %s", cantidad, r.Code, r.Body)
			}
		}
	})

	demasiados := make([]string, domain.MaxIDsConsulta+1)
	for i := range demasiados {
		demasiados[i] = fmt.Sprintf("activo-%d", i)
	}
	antes := repo.consultas
	for _, caso := range []struct {
		nombre, cuerpo, codigo string
	}{
		{"vacío", `{"ids":[]}`, domain.CodigoLoteFueraDeRango},
		{"excede máximo", consulta(demasiados...), domain.CodigoLoteFueraDeRango},
		{"repetidos", consulta("PL-001-PS-01", "PL-001-PS-01"), domain.CodigoIDsRepetidos},
		{"formato inválido", consulta("PL-001-PS-01", "PL 001"), "SOLICITUD_INVALIDA"},
		{"id vacío", consulta(""), "SOLICITUD_INVALIDA"},
		{"id no texto", `{"ids":[7]}`, "SOLICITUD_INVALIDA"},
		{"ids nulo", `{"ids":null}`, "SOLICITUD_INVALIDA"},
		{"ids ausente", `{}`, "SOLICITUD_INVALIDA"},
		{"campo extra", `{"ids":["PL-001-PS-01"],"extra":true}`, "SOLICITUD_INVALIDA"},
		{"sobrante", consulta("PL-001-PS-01") + `]`, "SOLICITUD_INVALIDA"},
	} {
		t.Run(caso.nombre, func(t *testing.T) {
			r := pedir(h, http.MethodPost, ruta, caso.cuerpo)
			cuerpo := decodificar[cuerpoError](t, r)
			if r.Code != http.StatusBadRequest || cuerpo.Codigo != caso.codigo || repo.consultas != antes {
				t.Fatalf("respuesta = %d %s, consultas = %d", r.Code, r.Body, repo.consultas-antes)
			}
		})
	}
}
