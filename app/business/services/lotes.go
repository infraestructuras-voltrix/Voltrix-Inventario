package services

import (
	"context"
	"errors"
	"time"

	"voltrix/inventario/app/business/domain"
	"voltrix/inventario/app/business/workers"
)

// EsperaLote es el tiempo máximo para procesar un lote completo de cambios de estado.
const EsperaLote = 10 * time.Second

// Lotes es el caso de uso de las operaciones por lote que usa Telemetría (Equipo 2):
// validar varios activos en una llamada (HU-INV-04) y aplicar cambios de estado en paralelo
// (HU-INV-05 y HU-INV-06).
type Lotes struct {
	repositorio RepositorioLotes
	workers     int
}

// NuevoLotes crea el caso de uso. workers es el máximo de workers por lote (core.Config.Workers).
func NuevoLotes(repositorio RepositorioLotes, workers int) *Lotes {
	return &Lotes{repositorio: repositorio, workers: workers}
}

// Consultar devuelve los activos pedidos en el orden de ids y, aparte y también en orden, los
// identificadores que no existen. Un identificador desconocido no es un error.
func (l *Lotes) Consultar(ctx context.Context, ids []string) (domain.ResultadoConsulta, error) {
	if err := domain.ValidarIDs(ids, domain.MaxIDsConsulta, "ids"); err != nil {
		return domain.ResultadoConsulta{}, err
	}
	ctx, cancel := context.WithTimeout(ctx, EsperaConsulta)
	defer cancel()
	activos, err := l.repositorio.BuscarActivos(ctx, ids)
	if err != nil {
		return domain.ResultadoConsulta{}, err
	}

	porID := make(map[string]domain.Activo, len(activos))
	for _, a := range activos {
		porID[a.ID] = a
	}
	resultado := domain.ResultadoConsulta{Encontrados: []domain.Activo{}, Desconocidos: []string{}}
	for _, id := range ids {
		if a, ok := porID[id]; ok {
			resultado.Encontrados = append(resultado.Encontrados, a)
		} else {
			resultado.Desconocidos = append(resultado.Desconocidos, id)
		}
	}
	return resultado, nil
}

// ActualizarEstados valida el lote completo (si algo es inválido no se aplica ningún cambio) y
// luego aplica los cambios con el pool de workers. La respuesta conserva la posición de cada
// cambio e informa el resumen, la duración y los workers usados.
func (l *Lotes) ActualizarEstados(ctx context.Context, cambios []domain.Cambio) (domain.ResultadoLote, error) {
	if err := domain.ValidarCambios(cambios); err != nil {
		return domain.ResultadoLote{}, err
	}
	ctx, cancel := context.WithTimeout(ctx, EsperaLote)
	defer cancel()

	n := workers.Efectivos(l.workers, len(cambios))
	inicio := time.Now()
	resultados, usados, err := workers.Procesar(ctx, cambios, n, l.repositorio.AplicarCambio)
	if errors.Is(err, context.DeadlineExceeded) && !errors.Is(err, domain.ErrNoDisponible) {
		err = domain.NoDisponible(err)
	}
	if err != nil {
		return domain.ResultadoLote{}, err
	}
	return domain.ResultadoLote{
		Resultados: resultados,
		Resumen:    domain.Resumir(resultados),
		DuracionMs: time.Since(inicio).Milliseconds(),
		Workers:    usados,
	}, nil
}
