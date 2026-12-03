package workers

import (
	"context"
	"errors"
	"fmt"
	"math/rand/v2"
	"slices"
	"sync"
	"testing"
	"time"

	"voltrix/inventario/app/business/domain"
)

// aplicarFalso simula el repositorio: cada activo tiene un estado guardado y la decisión la
// toma domain.Decidir, como en producción. Es seguro para varias goroutines a la vez.
type aplicarFalso struct {
	mu       sync.Mutex
	vigentes map[string]domain.EstadoVigente
	demora   time.Duration // demora aleatoria máxima por cambio (simula la espera de PostgreSQL)
}

func nuevoAplicarFalso(n int, demora time.Duration) *aplicarFalso {
	f := &aplicarFalso{vigentes: map[string]domain.EstadoVigente{}, demora: demora}
	t0 := time.Date(2026, 11, 19, 13, 0, 0, 0, time.UTC)
	for i := range n {
		f.vigentes[fmt.Sprintf("PL-001-PS-%02d", i)] = domain.EstadoVigente{Estado: "operativo", ActualizadoEn: t0}
	}
	return f
}

func (f *aplicarFalso) aplicar(_ context.Context, c domain.Cambio) (domain.ResultadoCambio, error) {
	if f.demora > 0 {
		time.Sleep(time.Duration(rand.Int64N(int64(f.demora))))
	}
	f.mu.Lock()
	defer f.mu.Unlock()
	vigente, ok := f.vigentes[c.ID]
	if !ok {
		return domain.ResultadoCambio{ID: c.ID, Resultado: domain.ResultadoDesconocido}, nil
	}
	resultado := domain.Decidir(vigente, c)
	if resultado == domain.ResultadoActualizado {
		vigente = domain.EstadoVigente{Estado: c.Estado, ActualizadoEn: c.ActualizadoEn}
		f.vigentes[c.ID] = vigente
	}
	return domain.ResultadoCambio{ID: c.ID, Resultado: resultado, EstadoVigente: vigente.Estado, ActualizadoEn: &vigente.ActualizadoEn}, nil
}

// loteMixto arma un lote con cambios de varios tipos de resultado.
func loteMixto(n int) []domain.Cambio {
	t1 := time.Date(2026, 11, 19, 14, 0, 0, 0, time.UTC)
	estados := []string{"en_mantenimiento", "fuera_de_servicio", "operativo"}
	lote := make([]domain.Cambio, 0, n+1)
	for i := range n {
		lote = append(lote, domain.Cambio{
			ID: fmt.Sprintf("PL-001-PS-%02d", i), Estado: estados[i%len(estados)],
			ActualizadoEn: t1.Add(time.Duration(i%5-2) * time.Hour),
		})
	}
	return append(lote, domain.Cambio{ID: "PL-999-PS-01", Estado: "operativo", ActualizadoEn: t1})
}

func TestEfectivos(t *testing.T) {
	for _, c := range []struct{ configurados, cambios, quiero int }{{4, 100, 4}, {8, 3, 3}, {0, 10, 1}, {4, 0, 1}} {
		if got := Efectivos(c.configurados, c.cambios); got != c.quiero {
			t.Errorf("Efectivos(%d, %d) = %d, quiero %d", c.configurados, c.cambios, got, c.quiero)
		}
	}
}

// TestEquivalencia es el criterio 1 de HU-INV-06: con el mismo lote y el mismo estado inicial,
// procesar con 1 worker o con N da los mismos resultados, en la misma posición, y el mismo
// estado final. Debe pasar con `go test -race` cuando Procesar reparta en paralelo (T-INV-04).
func TestEquivalencia(t *testing.T) {
	lote := loteMixto(60)
	base := nuevoAplicarFalso(60, 0)
	esperado, _, err := Procesar(context.Background(), lote, 1, base.aplicar)
	if err != nil {
		t.Fatal(err)
	}
	for _, workers := range []int{2, 4, 8, 16} {
		falso := nuevoAplicarFalso(60, 2*time.Millisecond)
		obtenido, _, err := Procesar(context.Background(), lote, workers, falso.aplicar)
		if err != nil {
			t.Fatal(err)
		}
		if len(obtenido) != len(esperado) {
			t.Fatalf("%d workers: %d resultados, quiero %d", workers, len(obtenido), len(esperado))
		}
		for i := range esperado {
			if obtenido[i].ID != lote[i].ID || obtenido[i].Resultado != esperado[i].Resultado {
				t.Errorf("%d workers, posición %d: %+v, quiero %+v", workers, i, obtenido[i], esperado[i])
			}
		}
		for id, v := range base.vigentes {
			if falso.vigentes[id] != v {
				t.Errorf("%d workers: estado final de %s = %+v, quiero %+v", workers, id, falso.vigentes[id], v)
			}
		}
	}
}

// Los cambios de un mismo activo se aplican en el orden en que llegaron (por eso el reparto
// es por hash(id) y no por posición).
func TestCambiosDelMismoActivoEnOrden(t *testing.T) {
	t0 := time.Date(2026, 11, 19, 14, 0, 0, 0, time.UTC)
	lote := []domain.Cambio{
		{ID: "PL-001-PS-01", Estado: "en_mantenimiento", ActualizadoEn: t0},
		{ID: "PL-001-PS-02", Estado: "fuera_de_servicio", ActualizadoEn: t0},
		{ID: "PL-001-PS-01", Estado: "operativo", ActualizadoEn: t0.Add(time.Hour)},
	}
	for _, workers := range []int{1, 4} {
		falso := nuevoAplicarFalso(3, time.Millisecond)
		resultados, _, err := Procesar(context.Background(), lote, workers, falso.aplicar)
		if err != nil {
			t.Fatal(err)
		}
		got := []string{resultados[0].Resultado, resultados[1].Resultado, resultados[2].Resultado}
		if want := []string{domain.ResultadoActualizado, domain.ResultadoActualizado, domain.ResultadoActualizado}; !slices.Equal(got, want) {
			t.Errorf("%d workers: %v, quiero %v", workers, got, want)
		}
		if falso.vigentes["PL-001-PS-01"].Estado != "operativo" {
			t.Errorf("%d workers: PL-001-PS-01 quedó en %s", workers, falso.vigentes["PL-001-PS-01"].Estado)
		}
	}
}

func TestErrorDetieneElLote(t *testing.T) {
	errBase := errors.New("base no disponible")
	falla := func(_ context.Context, c domain.Cambio) (domain.ResultadoCambio, error) {
		if c.ID == "PL-001-PS-03" {
			return domain.ResultadoCambio{}, errBase
		}
		return domain.ResultadoCambio{ID: c.ID, Resultado: domain.ResultadoSinCambios}, nil
	}
	for _, workers := range []int{1, 4} {
		if _, _, err := Procesar(context.Background(), loteMixto(10), workers, falla); !errors.Is(err, errBase) {
			t.Errorf("%d workers: err = %v, quiero %v", workers, err, errBase)
		}
	}
}
