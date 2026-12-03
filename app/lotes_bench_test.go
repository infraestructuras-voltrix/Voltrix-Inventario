package main

import (
	"fmt"
	"testing"
	"time"

	"voltrix/inventario/app/business/domain"
	"voltrix/inventario/app/business/workers"
	"voltrix/inventario/app/infrastructure"
)

// BenchmarkProcesarPostgres compara el reparto en workers contra PostgreSQL real, con un pool
// de conexiones del mismo tamaño que los workers.
func BenchmarkProcesarPostgres(b *testing.B) {
	db, ctx := abrirBDLotesPrueba(b)
	if _, err := infrastructure.Migrar(ctx, db); err != nil {
		b.Fatal(err)
	}
	const total = 10000
	t0 := time.Date(2026, 11, 29, 14, 0, 0, 0, time.UTC)
	if _, err := db.ExecContext(ctx, `INSERT INTO plantas (id, nombre, tipo, cliente_id, capacidad_instalada_kw, creado_en)
		VALUES ('PL-BENCH', 'Bench', 'solar', 'CL-1', 1, $1)`, t0); err != nil {
		b.Fatal(err)
	}
	if _, err := db.ExecContext(ctx, `INSERT INTO activos (id, planta_id, tipo, estado, capacidad_nominal_kw, actualizado_en)
		SELECT 'PL-BENCH-PS-' || g, 'PL-BENCH', 'panel_solar', 'operativo', 1, $1 FROM generate_series(1, $2) g`,
		t0, total); err != nil {
		b.Fatal(err)
	}

	// Cada iteración usa una marca más nueva y alterna el estado de cada activo, para que todo
	// cambio escriba.
	iteracion := 0
	estados := make([]string, total)
	for i := range estados {
		estados[i] = "operativo"
	}
	for _, n := range []int{1000, 10000} {
		for _, w := range []int{1, 2, 4, 8, 16} {
			b.Run(fmt.Sprintf("cambios=%d/workers=%d", n, w), func(b *testing.B) {
				db.SetMaxOpenConns(w)
				db.SetMaxIdleConns(w)
				// Sin las filas muertas de las corridas anteriores, cada caso parte de la misma tabla.
				if _, err := db.ExecContext(b.Context(), "VACUUM ANALYZE activos"); err != nil {
					b.Fatal(err)
				}
				aplicar := infrastructure.Lotes{DB: db}.AplicarCambio
				for b.Loop() {
					b.StopTimer()
					iteracion++
					marca := t0.Add(time.Duration(iteracion) * time.Second)
					lote := make([]domain.Cambio, n)
					for i := range lote {
						if estados[i] == "operativo" {
							estados[i] = "en_mantenimiento"
						} else {
							estados[i] = "operativo"
						}
						lote[i] = domain.Cambio{ID: fmt.Sprintf("PL-BENCH-PS-%d", i+1), Estado: estados[i], ActualizadoEn: marca}
					}
					b.StartTimer()
					resultados, _, err := workers.Procesar(b.Context(), lote, w, aplicar)
					if err != nil {
						b.Fatal(err)
					}
					for _, r := range resultados {
						if r.Resultado != domain.ResultadoActualizado {
							b.Fatalf("%s: %s", r.ID, r.Resultado)
						}
					}
				}
			})
		}
	}
}
