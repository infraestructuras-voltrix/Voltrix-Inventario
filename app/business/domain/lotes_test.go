package domain

import (
	"errors"
	"fmt"
	"testing"
	"time"
)

func TestPuedeTransicionar(t *testing.T) {
	permitidas := map[[2]string]bool{
		{"operativo", "en_mantenimiento"}:         true,
		{"operativo", "fuera_de_servicio"}:        true,
		{"en_mantenimiento", "operativo"}:         true,
		{"en_mantenimiento", "fuera_de_servicio"}: true,
		{"fuera_de_servicio", "en_mantenimiento"}: true,
	}
	marca := time.Date(2026, 11, 29, 14, 0, 0, 0, time.UTC)
	for _, desde := range EstadosActivo {
		for _, hacia := range EstadosActivo {
			if got, want := PuedeTransicionar(desde, hacia), permitidas[[2]string{desde, hacia}]; got != want {
				t.Errorf("PuedeTransicionar(%s, %s) = %v, quiero %v", desde, hacia, got, want)
			}
			esperado := ResultadoTransicionInvalida
			switch {
			case permitidas[[2]string{desde, hacia}]:
				esperado = ResultadoActualizado
			case desde == hacia:
				esperado = ResultadoSinCambios
			}
			vigente := EstadoVigente{Estado: desde, ActualizadoEn: marca}
			cambio := Cambio{Estado: hacia, ActualizadoEn: marca.Add(time.Second)}
			if got := Decidir(vigente, cambio); got != esperado {
				t.Errorf("Decidir(%s, %s) = %s, quiero %s", desde, hacia, got, esperado)
			}
		}
	}
}

func TestDecidir(t *testing.T) {
	t0 := time.Date(2026, 11, 19, 14, 0, 0, 0, time.UTC)
	antes, despues := t0.Add(-time.Minute), t0.Add(time.Minute)
	vigente := EstadoVigente{Estado: "operativo", ActualizadoEn: t0}

	casos := []struct {
		nombre string
		cambio Cambio
		quiero string
	}{
		{"marca posterior y transición permitida", Cambio{Estado: "en_mantenimiento", ActualizadoEn: despues}, ResultadoActualizado},
		{"reenvío: mismo instante y estado", Cambio{Estado: "operativo", ActualizadoEn: t0}, ResultadoSinCambios},
		{"marca anterior", Cambio{Estado: "fuera_de_servicio", ActualizadoEn: antes}, ResultadoAnterior},
		{"mismo instante y otro estado", Cambio{Estado: "en_mantenimiento", ActualizadoEn: t0}, ResultadoConflicto},
		{"marca posterior y mismo estado", Cambio{Estado: "operativo", ActualizadoEn: despues}, ResultadoSinCambios},
		// El mismo instante en otra zona horaria es el mismo instante.
		{"mismo instante con offset", Cambio{Estado: "operativo", ActualizadoEn: t0.In(time.FixedZone("COT", -5*3600))}, ResultadoSinCambios},
	}
	for _, c := range casos {
		if got := Decidir(vigente, c.cambio); got != c.quiero {
			t.Errorf("%s: Decidir = %s, quiero %s", c.nombre, got, c.quiero)
		}
	}

	fuera := EstadoVigente{Estado: "fuera_de_servicio", ActualizadoEn: t0}
	if got := Decidir(fuera, Cambio{Estado: "operativo", ActualizadoEn: despues}); got != ResultadoTransicionInvalida {
		t.Errorf("fuera_de_servicio → operativo: Decidir = %s, quiero %s", got, ResultadoTransicionInvalida)
	}
}

func TestResumirTieneTodasLasClaves(t *testing.T) {
	resumen := Resumir([]ResultadoCambio{{Resultado: ResultadoActualizado}, {Resultado: ResultadoActualizado}, {Resultado: ResultadoDesconocido}})
	if len(resumen) != len(Resultados) || resumen[ResultadoActualizado] != 2 || resumen[ResultadoDesconocido] != 1 || resumen[ResultadoConflicto] != 0 {
		t.Fatalf("resumen = %v", resumen)
	}
}

func codigoDe(err error) string {
	var e *Error
	if errors.As(err, &e) {
		return e.Codigo
	}
	return ""
}

func TestValidarIDs(t *testing.T) {
	muchos := make([]string, MaxIDsConsulta+1)
	for i := range muchos {
		muchos[i] = fmt.Sprintf("PL-001-PS-%03d", i)
	}
	casos := []struct {
		nombre string
		ids    []string
		codigo string // "" = válido; "-" = inválido sin código propio (SOLICITUD_INVALIDA)
	}{
		{"válido", []string{"PL-001-PS-07", "PL-999-PS-01"}, ""},
		{"vacío", nil, CodigoLoteFueraDeRango},
		{"más del máximo", muchos, CodigoLoteFueraDeRango},
		{"justo el máximo", muchos[:MaxIDsConsulta], ""},
		{"repetidos", []string{"PL-001-PS-07", "PL-001-PS-07"}, CodigoIDsRepetidos},
		{"formato inválido", []string{"PL 001"}, "-"},
	}
	for _, c := range casos {
		err := ValidarIDs(c.ids, MaxIDsConsulta, "ids")
		switch {
		case c.codigo == "" && err != nil:
			t.Errorf("%s: error inesperado %v", c.nombre, err)
		case c.codigo != "" && !errors.Is(err, ErrSolicitudInvalida):
			t.Errorf("%s: quiero un error de solicitud inválida, obtuve %v", c.nombre, err)
		case c.codigo != "" && c.codigo != "-" && codigoDe(err) != c.codigo:
			t.Errorf("%s: código %q, quiero %q", c.nombre, codigoDe(err), c.codigo)
		}
	}
}

func TestValidarCambios(t *testing.T) {
	t0 := time.Date(2026, 11, 19, 14, 0, 0, 0, time.UTC)
	cambios := []Cambio{{ID: "PL-001-PS-07", Estado: "en_mantenimiento", ActualizadoEn: t0}}
	if err := ValidarCambios(cambios); err != nil || cambios[0].Origen != OrigenPorDefecto {
		t.Fatalf("lote válido: err=%v origen=%q", err, cambios[0].Origen)
	}
	invalidos := [][]Cambio{
		{{ID: "PL-001-PS-07", Estado: "roto", ActualizadoEn: t0}},
		{{ID: "PL-001-PS-07", Estado: "operativo"}},
		{{ID: "PL-001-PS-07", Estado: "operativo", ActualizadoEn: t0, Origen: "satelite"}},
		{{ID: "PL-001-PS-07", Estado: "operativo", ActualizadoEn: t0}, {ID: "PL-001-PS-07", Estado: "operativo", ActualizadoEn: t0}},
	}
	for i, lote := range invalidos {
		if err := ValidarCambios(lote); !errors.Is(err, ErrSolicitudInvalida) {
			t.Errorf("lote inválido %d: quiero solicitud inválida, obtuve %v", i, err)
		}
	}
}
