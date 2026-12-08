package main

import (
	"context"
	"database/sql"
	"fmt"
	"maps"
	"os"
	"strings"
	"testing"
	"time"

	"github.com/lib/pq"

	"voltrix/inventario/app/business/domain"
	"voltrix/inventario/app/business/services"
	"voltrix/inventario/app/infrastructure"
)

func abrirBDLotesPrueba(t testing.TB) (*sql.DB, context.Context) {
	t.Helper()
	dsn := os.Getenv("INVENTARIO_TEST_DSN")
	if dsn == "" {
		t.Skip("defina INVENTARIO_TEST_DSN para probar contra PostgreSQL")
	}
	if strings.HasPrefix(dsn, "postgres://") || strings.HasPrefix(dsn, "postgresql://") {
		var err error
		dsn, err = pq.ParseURL(dsn)
		if err != nil {
			t.Fatal(err)
		}
	}
	ctx, cancelar := context.WithTimeout(context.Background(), 30*time.Second)
	t.Cleanup(cancelar)
	admin, err := sql.Open("postgres", dsn)
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { admin.Close() })
	esquema := fmt.Sprintf("prueba_lotes_%d", time.Now().UnixNano())
	if _, err := admin.ExecContext(ctx, "CREATE SCHEMA "+esquema); err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() {
		if _, err := admin.Exec("DROP SCHEMA " + esquema + " CASCADE"); err != nil {
			t.Errorf("borrar esquema de prueba: %v", err)
		}
	})
	db, err := sql.Open("postgres", dsn+" search_path="+esquema)
	if err != nil {
		t.Fatal(err)
	}
	db.SetMaxOpenConns(4)
	t.Cleanup(func() { db.Close() })
	return db, ctx
}

func TestActualizarEstadosConcurrentesMismoActivoPostgres(t *testing.T) {
	db, ctx := abrirBDLotesPrueba(t)
	if _, err := infrastructure.Migrar(ctx, db); err != nil {
		t.Fatal(err)
	}

	const id = "HU06-1"
	inicial := time.Date(2026, 11, 29, 14, 0, 0, 0, time.UTC)
	marca := inicial.Add(time.Second)
	if _, err := db.ExecContext(ctx, `INSERT INTO activos
		(id, planta_id, tipo, estado, capacidad_nominal_kw, actualizado_en)
		VALUES ($1, 'PL-001', 'panel_solar', 'operativo', 1, $2)`, id, inicial); err != nil {
		t.Fatal(err)
	}

	lotes := services.NuevoLotes(infrastructure.Lotes{DB: db}, 4)
	type respuesta struct {
		lote domain.ResultadoLote
		err  error
	}
	inicio := make(chan struct{})
	respuestas := make(chan respuesta, 2)
	for _, estado := range []string{"en_mantenimiento", "fuera_de_servicio"} {
		go func() {
			<-inicio
			lote, err := lotes.ActualizarEstados(ctx, []domain.Cambio{
				{ID: id, Estado: estado, ActualizadoEn: marca},
			})
			respuestas <- respuesta{lote: lote, err: err}
		}()
	}
	close(inicio)
	primera, segunda := <-respuestas, <-respuestas

	var estadoBD string
	var marcaBD time.Time
	if err := db.QueryRowContext(ctx, "SELECT estado, actualizado_en FROM activos WHERE id = $1", id).
		Scan(&estadoBD, &marcaBD); err != nil {
		t.Fatal(err)
	}
	if !marcaBD.Equal(marca) {
		t.Fatalf("marca persistida = %v, quiero %v", marcaBD, marca)
	}

	conteo := map[string]int{}
	for _, r := range []respuesta{primera, segunda} {
		if r.err != nil || len(r.lote.Resultados) != 1 {
			t.Fatalf("respuesta del lote: %+v, error: %v", r.lote, r.err)
		}
		got := r.lote.Resultados[0]
		if got.ID != id || got.EstadoVigente != estadoBD || got.ActualizadoEn == nil || !got.ActualizadoEn.Equal(marca) {
			t.Fatalf("resultado incompatible con el activo persistido: %+v", got)
		}
		conteo[got.Resultado]++
	}
	if conteo[domain.ResultadoActualizado] != 1 || conteo[domain.ResultadoConflicto] != 1 {
		t.Fatalf("resultados = %v, quiero un actualizado y un conflicto", conteo)
	}
}

func TestActualizarEstadosLoteMixtoPostgres(t *testing.T) {
	db, ctx := abrirBDLotesPrueba(t)
	if _, err := infrastructure.Migrar(ctx, db); err != nil {
		t.Fatal(err)
	}

	t0 := time.Date(2026, 11, 29, 14, 0, 0, 0, time.UTC)
	nuevo := t0.Add(time.Second + 123456789*time.Nanosecond)
	guardado := nuevo.Truncate(time.Microsecond)
	casos := []struct {
		id, inicial, pedido, resultado string
		marca                          time.Time
	}{
		{"HU05-6", "", "en_mantenimiento", "desconocido", nuevo},
		{"HU05-1", "operativo", "fuera_de_servicio", "actualizado", nuevo},
		{"HU05-2", "operativo", "operativo", "sin_cambios", t0.In(time.FixedZone("COT", -5*3600))},
		{"HU05-3", "operativo", "en_mantenimiento", "anterior", t0.Add(-time.Second)},
		{"HU05-4", "operativo", "en_mantenimiento", "conflicto", t0},
		{"HU05-5", "fuera_de_servicio", "operativo", "transicion_invalida", nuevo},
	}
	var cambios []domain.Cambio
	idTransaccion := map[string]string{}
	for _, c := range casos {
		cambios = append(cambios, domain.Cambio{ID: c.id, Estado: c.pedido, ActualizadoEn: c.marca})
		if c.inicial == "" {
			continue
		}
		var xmin string
		err := db.QueryRowContext(ctx, `INSERT INTO activos
			(id, planta_id, tipo, estado, capacidad_nominal_kw, actualizado_en)
			VALUES ($1, 'PL-001', 'panel_solar', $2, 1, $3) RETURNING xmin::text`, c.id, c.inicial, t0).Scan(&xmin)
		if err != nil {
			t.Fatal(err)
		}
		idTransaccion[c.id] = xmin
	}
	lotes := services.NuevoLotes(infrastructure.Lotes{DB: db}, 4)

	for _, reenvio := range []bool{false, true} {
		resultado, err := lotes.ActualizarEstados(ctx, cambios)
		if err != nil || len(resultado.Resultados) != len(casos) || resultado.Workers != 4 || resultado.DuracionMs < 0 {
			t.Fatalf("reenvío=%v: %+v, %v", reenvio, resultado, err)
		}
		resumen := domain.Resumir(nil)
		for i, c := range casos {
			esperado := c.resultado
			if reenvio && esperado == domain.ResultadoActualizado {
				esperado = domain.ResultadoSinCambios
			}
			resumen[esperado]++
			got := resultado.Resultados[i]
			if got.ID != c.id || got.Resultado != esperado {
				t.Fatalf("resultado en posición %d: %+v, quiero %s/%s", i, got, c.id, esperado)
			}
			if c.inicial == "" {
				if got.EstadoVigente != "" || got.ActualizadoEn != nil {
					t.Fatalf("desconocido con estado: %+v", got)
				}
				continue
			}
			estado, marca := c.inicial, t0
			if c.resultado == domain.ResultadoActualizado {
				estado, marca = c.pedido, guardado
			}
			if got.EstadoVigente != estado || got.ActualizadoEn == nil || !got.ActualizadoEn.Equal(marca) {
				t.Fatalf("estado retornado: %+v, quiero %s/%v", got, estado, marca)
			}
			var estadoBD, xmin string
			var marcaBD time.Time
			err := db.QueryRowContext(ctx, "SELECT estado, actualizado_en, xmin::text FROM activos WHERE id = $1", c.id).
				Scan(&estadoBD, &marcaBD, &xmin)
			debeEscribir := !reenvio && c.resultado == domain.ResultadoActualizado
			if err != nil || estadoBD != estado || !marcaBD.Equal(marca) || (xmin != idTransaccion[c.id]) != debeEscribir {
				t.Fatalf("BD para %s: %s %v xmin=%s, err=%v", c.id, estadoBD, marcaBD, xmin, err)
			}
			idTransaccion[c.id] = xmin
		}
		if !maps.Equal(resultado.Resumen, resumen) {
			t.Fatalf("resumen = %v, quiero %v", resultado.Resumen, resumen)
		}
	}

	antes := maps.Clone(idTransaccion)
	invalido := []domain.Cambio{
		{ID: "HU05-1", Estado: "en_mantenimiento", ActualizadoEn: nuevo.Add(time.Minute)},
		{ID: "HU05-2", Estado: "roto", ActualizadoEn: nuevo},
	}
	if _, err := lotes.ActualizarEstados(ctx, invalido); err == nil {
		t.Fatal("el lote inválido debía fallar")
	}
	for id := range idTransaccion {
		var xmin string
		if err := db.QueryRowContext(ctx, "SELECT xmin::text FROM activos WHERE id = $1", id).
			Scan(&xmin); err != nil {
			t.Fatal(err)
		}
		idTransaccion[id] = xmin
	}
	if !maps.Equal(antes, idTransaccion) {
		t.Fatalf("el lote inválido escribió en PostgreSQL: %v → %v", antes, idTransaccion)
	}
}
