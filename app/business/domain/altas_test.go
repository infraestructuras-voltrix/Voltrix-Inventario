package domain

import (
	"errors"
	"math"
	"testing"
)

func TestValidarActivoNuevo(t *testing.T) {
	valido := func() ActivoNuevo {
		return ActivoNuevo{ID: "PL-001-PS-90", PlantaID: "PL-001", Tipo: "panel_solar", CapacidadNominalKw: 0.55}
	}

	a := valido()
	if err := ValidarActivoNuevo(&a); err != nil || a.Estado != EstadoInicial {
		t.Fatalf("activo válido: err=%v estado=%q", err, a.Estado)
	}

	casos := map[string]func(*ActivoNuevo){
		"id inválido":        func(a *ActivoNuevo) { a.ID = "PL 001" },
		"id vacío":           func(a *ActivoNuevo) { a.ID = "" },
		"planta inválida":    func(a *ActivoNuevo) { a.PlantaID = "" },
		"tipo desconocido":   func(a *ActivoNuevo) { a.Tipo = "inversor" },
		"estado desconocido": func(a *ActivoNuevo) { a.Estado = "roto" },
		"capacidad cero":     func(a *ActivoNuevo) { a.CapacidadNominalKw = 0 },
		"capacidad negativa": func(a *ActivoNuevo) { a.CapacidadNominalKw = -1 },
		"capacidad NaN":      func(a *ActivoNuevo) { a.CapacidadNominalKw = math.NaN() },
	}
	for nombre, cambiar := range casos {
		a := valido()
		cambiar(&a)
		if err := ValidarActivoNuevo(&a); !errors.Is(err, ErrSolicitudInvalida) {
			t.Errorf("%s: err = %v, quiero solicitud inválida", nombre, err)
		}
	}
}
