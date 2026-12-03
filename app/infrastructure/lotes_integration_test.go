package infrastructure

import (
	"fmt"
	"slices"
	"testing"

	"voltrix/inventario/app/business/domain"
)

// BuscarActivos contra PostgreSQL con la semilla real (HU-INV-04): una sola consulta devuelve
// los activos que existen y omite los desconocidos. Se omite sin INVENTARIO_TEST_DSN.
func TestBuscarActivosLoteMixto(t *testing.T) {
	db, ctx := abrirPrueba(t)
	if _, err := Migrar(ctx, db); err != nil {
		t.Fatal(err)
	}
	lotes := Lotes{DB: db}

	activos, err := lotes.BuscarActivos(ctx, []string{"PL-001-PS-07", "PL-999-PS-01", "PL-002-TB-01", "PL-001-PS-01"})
	if err != nil {
		t.Fatal(err)
	}
	porID := map[string]domain.Activo{}
	for _, a := range activos {
		porID[a.ID] = a
	}
	ids := make([]string, 0, len(porID))
	for id := range porID {
		ids = append(ids, id)
	}
	slices.Sort(ids)
	if !slices.Equal(ids, []string{"PL-001-PS-01", "PL-001-PS-07", "PL-002-TB-01"}) || len(activos) != 3 {
		t.Fatalf("encontrados = %v (%d filas)", ids, len(activos))
	}
	panel := porID["PL-001-PS-07"]
	if panel.PlantaID != "PL-001" || panel.Tipo != "panel_solar" || panel.Estado != "operativo" ||
		panel.CapacidadNominalKw != 0.55 || panel.FechaInstalacion == nil ||
		panel.FechaInstalacion.Format("2006-01-02") != "2025-03-14" || panel.ActualizadoEn.IsZero() {
		t.Fatalf("activo de ejemplo: %+v", panel)
	}
	if turbina := porID["PL-002-TB-01"]; turbina.Tipo != "turbina" || turbina.Estado != "en_mantenimiento" {
		t.Fatalf("turbina de ejemplo: %+v", turbina)
	}

	// Ninguno existe: lista vacía, no error.
	if activos, err := lotes.BuscarActivos(ctx, []string{"PL-999-PS-01", "PL-998-TB-01"}); err != nil || len(activos) != 0 {
		t.Fatalf("todos desconocidos: %v, %v", activos, err)
	}

	// El tope del contrato (200 ids) cabe en una consulta.
	ids200 := make([]string, domain.MaxIDsConsulta)
	for i := range ids200 {
		ids200[i] = fmt.Sprintf("desconocido-%03d", i)
	}
	ids200[0] = "PL-001-PS-07"
	if activos, err := lotes.BuscarActivos(ctx, ids200); err != nil || len(activos) != 1 {
		t.Fatalf("lote de 200: %d activos, %v", len(activos), err)
	}
}
