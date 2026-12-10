package workers

import (
	"context"
	"errors"
	"hash/fnv"
	"sync"

	"voltrix/inventario/app/business/domain"
)

// Aplicar aplica un cambio de estado y devuelve su resultado. La provee
// app/business/services (en producción, el repositorio con SELECT … FOR UPDATE; en las pruebas
// y en el benchmark, un doble).
type Aplicar func(ctx context.Context, cambio domain.Cambio) (domain.ResultadoCambio, error)

// Efectivos devuelve cuántos workers usar para un lote: los configurados, pero nunca más que
// los cambios del lote ni menos de uno.
func Efectivos(configurados, cambios int) int {
	return max(1, min(configurados, cambios))
}

// Procesar aplica todos los cambios y devuelve un resultado por cambio, en la misma posición
// que el cambio en la entrada, y el número de workers usados. Un error transitorio de la base
// se reintenta una vez; si persiste o es de otro tipo, deja de repartir y lo devuelve. Lo ya
// aplicado queda aplicado y el reenvío del lote es idempotente.
//
// Con workers <= 1 es un bucle secuencial (línea base del benchmark); con más, reparte por
// hash(id) mod workers.
func Procesar(ctx context.Context, cambios []domain.Cambio, workers int, aplicar Aplicar) ([]domain.ResultadoCambio, int, error) {
	if workers <= 1 {
		resultados, err := procesarSecuencial(ctx, cambios, aplicar)
		return resultados, 1, err
	}
	ctx, cancel := context.WithCancelCause(ctx)
	defer cancel(nil)

	resultados := make([]domain.ResultadoCambio, len(cambios))
	var primerError error
	var unaVez sync.Once
	canales := make([]chan int, workers)
	var wg sync.WaitGroup
	for w := range canales {
		canales[w] = make(chan int)
		wg.Go(func() {
			for i := range canales[w] {
				if ctx.Err() != nil {
					continue
				}
				resultado, err := aplicarConReintento(ctx, aplicar, cambios[i])
				if err != nil {
					unaVez.Do(func() { primerError = err })
					cancel(err)
					continue
				}
				resultados[i] = resultado
			}
		})
	}
reparto:
	for i, cambio := range cambios {
		h := fnv.New32a()
		h.Write([]byte(cambio.ID))
		select {
		case canales[int(h.Sum32()%uint32(workers))] <- i:
		case <-ctx.Done():
			break reparto
		}
	}
	for _, c := range canales {
		close(c)
	}
	wg.Wait()
	if primerError != nil {
		return nil, workers, primerError
	}
	if err := context.Cause(ctx); err != nil {
		return nil, workers, err
	}
	return resultados, workers, nil
}

// aplicarConReintento repite una vez el cambio si la base no estaba disponible.
func aplicarConReintento(ctx context.Context, aplicar Aplicar, cambio domain.Cambio) (domain.ResultadoCambio, error) {
	resultado, err := aplicar(ctx, cambio)
	if errors.Is(err, domain.ErrNoDisponible) && ctx.Err() == nil {
		return aplicar(ctx, cambio)
	}
	return resultado, err
}

// procesarSecuencial aplica los cambios uno por uno, en el orden de entrada.
func procesarSecuencial(ctx context.Context, cambios []domain.Cambio, aplicar Aplicar) ([]domain.ResultadoCambio, error) {
	resultados := make([]domain.ResultadoCambio, len(cambios))
	for i, cambio := range cambios {
		if err := ctx.Err(); err != nil {
			return nil, err
		}
		resultado, err := aplicarConReintento(ctx, aplicar, cambio)
		if err != nil {
			return nil, err
		}
		resultados[i] = resultado
	}
	return resultados, nil
}
