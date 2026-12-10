package infrastructure

import (
	"errors"
	"testing"
	"time"

	"voltrix/inventario/app/business/domain"
)

// InsertarActivo contra PostgreSQL (HU-INV-03): guarda el activo, rechaza un id repetido y una
// planta inexistente. Se omite sin INVENTARIO_TEST_DSN.
func TestInsertarActivo(t *testing.T) {
	db, ctx := abrirPrueba(t)
	if _, err := Migrar(ctx, db); err != nil {
		t.Fatal(err)
	}
	const id = "PRUEBA-ALTA-01"
	limpiar := func() {
		if _, err := db.ExecContext(ctx, "DELETE FROM activos WHERE id = $1", id); err != nil {
			t.Errorf("limpiar %s: %v", id, err)
		}
	}
	limpiar()
	t.Cleanup(limpiar)

	fecha := time.Date(2025, 3, 14, 0, 0, 0, 0, time.UTC)
	marca := time.Date(2026, 12, 3, 15, 0, 0, 123456000, time.UTC)
	activo := domain.Activo{ID: id, PlantaID: "PL-001", Tipo: "panel_solar", Estado: "operativo",
		CapacidadNominalKw: 0.55, FechaInstalacion: &fecha, ActualizadoEn: marca}
	altas := Altas{DB: db}

	guardado, err := altas.InsertarActivo(ctx, activo)
	if err != nil {
		t.Fatal(err)
	}
	if guardado.ID != id || guardado.CapacidadNominalKw != 0.55 || !guardado.ActualizadoEn.Equal(marca) ||
		guardado.FechaInstalacion == nil || guardado.FechaInstalacion.Format("2006-01-02") != "2025-03-14" {
		t.Fatalf("guardado = %+v", guardado)
	}
	if leido, err := (Catalogo{DB: db}).BuscarActivo(ctx, id); err != nil || leido.PlantaID != "PL-001" {
		t.Fatalf("leído = %+v, %v", leido, err)
	}

	if _, err := altas.InsertarActivo(ctx, activo); !errors.Is(err, domain.ErrDuplicado) {
		t.Fatalf("repetido: err = %v, quiero duplicado", err)
	}

	sinFecha := activo
	sinFecha.ID, sinFecha.PlantaID, sinFecha.FechaInstalacion = id+"-X", "PL-999", nil
	if _, err := altas.InsertarActivo(ctx, sinFecha); !errors.Is(err, domain.ErrPlantaDesconocida) {
		t.Fatalf("planta inexistente: err = %v, quiero planta desconocida", err)
	}
}

// InsertarPlanta contra PostgreSQL (HU-INV-03): guarda la planta con municipio opcional y
// rechaza un id repetido. Se omite sin INVENTARIO_TEST_DSN.
func TestInsertarPlanta(t *testing.T) {
	db, ctx := abrirPrueba(t)
	if _, err := Migrar(ctx, db); err != nil {
		t.Fatal(err)
	}
	const id = "PRUEBA-PLANTA-01"
	limpiar := func() {
		if _, err := db.ExecContext(ctx, "DELETE FROM plantas WHERE id = $1", id); err != nil {
			t.Errorf("limpiar %s: %v", id, err)
		}
	}
	limpiar()
	t.Cleanup(limpiar)

	marca := time.Date(2026, 12, 3, 15, 0, 0, 123456000, time.UTC)
	planta := domain.Planta{ID: id, Nombre: "Planta de prueba", Tipo: "eolica", ClienteID: "CLI-PRUEBA",
		CapacidadInstaladaKw: 0, CreadoEn: marca}
	altas := Altas{DB: db}

	guardada, err := altas.InsertarPlanta(ctx, planta)
	if err != nil {
		t.Fatal(err)
	}
	if guardada.ID != id || guardada.Municipio != nil || !guardada.CreadoEn.Equal(marca) {
		t.Fatalf("guardada = %+v", guardada)
	}
	if leida, err := (Catalogo{DB: db}).BuscarPlanta(ctx, id); err != nil || leida.Resumen.TotalActivos != 0 {
		t.Fatalf("leída = %+v, %v", leida, err)
	}
	if _, err := altas.InsertarPlanta(ctx, planta); !errors.Is(err, domain.ErrDuplicado) {
		t.Fatalf("repetida: err = %v, quiero duplicado", err)
	}
}
