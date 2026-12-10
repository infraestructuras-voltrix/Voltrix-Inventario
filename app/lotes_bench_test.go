package main

import (
	"crypto/sha256"
	"database/sql"
	"fmt"
	"os"
	"testing"
	"time"

	"voltrix/inventario/app/business/domain"
	"voltrix/inventario/app/business/workers"
	"voltrix/inventario/app/infrastructure"
)

// huellasBench guarda, por tamaño de lote, los hashes de la primera corrida: todas las demás
// deben dar lo mismo.
var huellasBench = map[int][2]string{}

// BenchmarkProcesarPostgres compara el reparto en workers contra PostgreSQL real, con un pool
// de conexiones del mismo tamaño que los workers. Cada corrida parte de la misma tabla.
func BenchmarkProcesarPostgres(b *testing.B) {
	db, ctx := abrirBDLotesPrueba(b)
	if _, err := infrastructure.Migrar(ctx, db); err != nil {
		b.Fatal(err)
	}
	const total = 50000
	t0 := time.Date(2026, 11, 29, 14, 0, 0, 0, time.UTC)
	if _, err := db.ExecContext(b.Context(), `INSERT INTO plantas (id, nombre, tipo, cliente_id, capacidad_instalada_kw, creado_en)
		VALUES ('PL-BENCH', 'Bench', 'solar', 'CL-1', 1, $1)`, t0); err != nil {
		b.Fatal(err)
	}
	if _, err := db.ExecContext(b.Context(), `INSERT INTO activos (id, planta_id, tipo, estado, capacidad_nominal_kw, actualizado_en)
		SELECT 'PL-BENCH-PS-' || g, 'PL-BENCH', 'panel_solar', 'operativo', 1, $1 FROM generate_series(1, $2) g`,
		t0, total); err != nil {
		b.Fatal(err)
	}
	if _, err := db.ExecContext(b.Context(), "CREATE TABLE activos_plantilla AS TABLE activos"); err != nil {
		b.Fatal(err)
	}
	restaurar := func(b *testing.B) {
		b.Helper()
		for _, q := range []string{
			"TRUNCATE activos",
			"INSERT INTO activos SELECT * FROM activos_plantilla",
			"ANALYZE activos",
		} {
			if _, err := db.ExecContext(b.Context(), q); err != nil {
				b.Fatal(err)
			}
		}
	}

	marca := t0.Add(time.Second)
	for _, n := range []int{1000, 10000, 50000} {
		lote := make([]domain.Cambio, n)
		for i := range lote {
			lote[i] = domain.Cambio{ID: fmt.Sprintf("PL-BENCH-PS-%d", i+1), Estado: "en_mantenimiento", ActualizadoEn: marca}
		}
		for _, w := range []int{1, 2, 4, 8, 16} {
			b.Run(fmt.Sprintf("cambios=%d/workers=%d", n, w), func(b *testing.B) {
				db.SetMaxOpenConns(w)
				db.SetMaxIdleConns(w)
				aplicar := infrastructure.Lotes{DB: db}.AplicarCambio

				restaurar(b)
				if _, _, err := workers.Procesar(b.Context(), lote, w, aplicar); err != nil {
					b.Fatal(err)
				}
				for b.Loop() {
					b.StopTimer()
					restaurar(b)
					b.StartTimer()
					inicio := time.Now()
					resultados, _, err := workers.Procesar(b.Context(), lote, w, aplicar)
					ms := float64(time.Since(inicio).Microseconds()) / 1000
					b.StopTimer()
					if err != nil {
						b.Fatal(err)
					}

					hr := sha256.New()
					for _, r := range resultados {
						if r.Resultado != domain.ResultadoActualizado {
							b.Fatalf("%s: %s", r.ID, r.Resultado)
						}
						fmt.Fprintf(hr, "%s|%s|%s\n", r.ID, r.Resultado, r.EstadoVigente)
					}
					he, err := hashEstadoBench(b, db)
					if err != nil {
						b.Fatal(err)
					}
					huella := [2]string{fmt.Sprintf("%x", hr.Sum(nil))[:12], he}
					if previa, ok := huellasBench[n]; !ok {
						huellasBench[n] = huella
					} else if previa != huella {
						b.Fatalf("cambios=%d workers=%d: hashes %v distintos de la primera corrida %v", n, w, huella, previa)
					}
					if err := anexarCSVBench(n, w, ms, huella); err != nil {
						b.Fatal(err)
					}
					b.StartTimer()
				}
			})
		}
	}
}

func hashEstadoBench(b *testing.B, db *sql.DB) (string, error) {
	rows, err := db.QueryContext(b.Context(), "SELECT id, estado, actualizado_en FROM activos ORDER BY id")
	if err != nil {
		return "", err
	}
	defer rows.Close()
	h := sha256.New()
	for rows.Next() {
		var id, estado string
		var en time.Time
		if err := rows.Scan(&id, &estado, &en); err != nil {
			return "", err
		}
		fmt.Fprintf(h, "%s|%s|%s\n", id, estado, en.UTC().Format(time.RFC3339Nano))
	}
	if err := rows.Err(); err != nil {
		return "", err
	}
	return fmt.Sprintf("%x", h.Sum(nil))[:12], nil
}

// anexarCSVBench agrega una línea a INVENTARIO_BENCH_CSV, si está definido.
func anexarCSVBench(n, w int, ms float64, huella [2]string) error {
	ruta := os.Getenv("INVENTARIO_BENCH_CSV")
	if ruta == "" {
		return nil
	}
	f, err := os.OpenFile(ruta, os.O_APPEND|os.O_CREATE|os.O_WRONLY, 0o644)
	if err != nil {
		return err
	}
	defer f.Close()
	if info, err := f.Stat(); err == nil && info.Size() == 0 {
		fmt.Fprintln(f, "cambios,workers,ms,hash_resultados,hash_estado")
	}
	_, err = fmt.Fprintf(f, "%d,%d,%.1f,%s,%s\n", n, w, ms, huella[0], huella[1])
	return err
}
