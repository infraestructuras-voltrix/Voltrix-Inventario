package api

import (
	"encoding/json"
	"net/http"
	"regexp"
	"strings"
	"time"

	"voltrix/inventario/app/business/domain"
	"voltrix/inventario/app/business/services"
)

type cambioDTO struct {
	ID            string          `json:"id"`
	Estado        string          `json:"estado"`
	ActualizadoEn string          `json:"actualizadoEn"`
	Origen        json.RawMessage `json:"origen"`
}

type resultadoCambioDTO struct {
	ID            string `json:"id"`
	Resultado     string `json:"resultado"`
	EstadoVigente string `json:"estadoVigente,omitempty"`
	ActualizadoEn string `json:"actualizadoEn,omitempty"`
}

type resultadoLoteDTO struct {
	Resultados []resultadoCambioDTO `json:"resultados"`
	Resumen    map[string]int       `json:"resumen"`
	DuracionMs int64                `json:"duracionMs"`
	Workers    int                  `json:"workers"`
}

type resultadoConsultaDTO struct {
	Encontrados  []activoDTO `json:"encontrados"`
	Desconocidos []string    `json:"desconocidos"`
}

// manejarConsultarLote atiende POST /activos/consulta (HU-INV-04): Telemetría valida en una
// llamada los activos de un lote de lecturas. Los ids que no existen no son un error: vuelven
// en desconocidos. Los límites (1 a 200, sin repetidos, formato) los valida el caso de uso.
func manejarConsultarLote(lotes *services.Lotes) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		var solicitud struct {
			IDs []string `json:"ids"`
		}
		if err := LeerJSON(w, r, &solicitud); err != nil {
			ResponderError(w, r, err)
			return
		}
		if solicitud.IDs == nil {
			ResponderError(w, r, domain.Invalido("ids debe ser un arreglo."))
			return
		}

		resultado, err := lotes.Consultar(r.Context(), solicitud.IDs)
		if err != nil {
			ResponderError(w, r, err)
			return
		}
		respuesta := resultadoConsultaDTO{
			Encontrados:  make([]activoDTO, len(resultado.Encontrados)),
			Desconocidos: resultado.Desconocidos,
		}
		for i, activo := range resultado.Encontrados {
			respuesta.Encontrados[i] = nuevoActivoDTO(activo)
		}
		EscribirJSON(w, http.StatusOK, respuesta)
	}
}

// time.Parse completa la validación del calendario y la hora. El patrón exige la
// sintaxis RFC 3339, incluida una zona válida, aun donde el parser de Go es permisivo.
var marcaRFC3339 = regexp.MustCompile(`^[0-9]{4}-[0-9]{2}-[0-9]{2}[Tt][0-9]{2}:[0-9]{2}:[0-9]{2}(\.[0-9]+)?([Zz]|[+-]([01][0-9]|2[0-3]):[0-5][0-9])$`)

func manejarActualizarEstados(lotes *services.Lotes) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		var solicitud struct {
			Cambios []cambioDTO `json:"cambios"`
		}
		if err := LeerJSON(w, r, &solicitud); err != nil {
			ResponderError(w, r, err)
			return
		}
		if solicitud.Cambios == nil {
			ResponderError(w, r, domain.Invalido("cambios debe ser un arreglo."))
			return
		}

		cambios := make([]domain.Cambio, len(solicitud.Cambios))
		if len(cambios) <= domain.MaxCambiosPorLote {
			for i, dto := range solicitud.Cambios {
				marca, err := time.Parse(time.RFC3339, strings.ToUpper(dto.ActualizadoEn))
				if err != nil || !marcaRFC3339.MatchString(dto.ActualizadoEn) {
					ResponderError(w, r, domain.Invalido("actualizadoEn debe ser una fecha RFC 3339 con zona."))
					return
				}
				var origen string
				if dto.Origen != nil && (json.Unmarshal(dto.Origen, &origen) != nil || origen == "") {
					ResponderError(w, r, domain.Invalido("origen debe ser telemetria, mantenimiento o manual."))
					return
				}
				cambios[i] = domain.Cambio{ID: dto.ID, Estado: dto.Estado, ActualizadoEn: marca, Origen: origen}
			}
		}

		resultado, err := lotes.ActualizarEstados(r.Context(), cambios)
		if err != nil {
			ResponderError(w, r, err)
			return
		}
		respuesta := resultadoLoteDTO{
			Resultados: make([]resultadoCambioDTO, len(resultado.Resultados)),
			Resumen:    resultado.Resumen,
			DuracionMs: resultado.DuracionMs,
			Workers:    resultado.Workers,
		}
		for i, item := range resultado.Resultados {
			dto := resultadoCambioDTO{ID: item.ID, Resultado: item.Resultado, EstadoVigente: item.EstadoVigente}
			if item.ActualizadoEn != nil {
				dto.ActualizadoEn = fechaHora(*item.ActualizadoEn)
			}
			respuesta.Resultados[i] = dto
		}
		EscribirJSON(w, http.StatusOK, respuesta)
	}
}
