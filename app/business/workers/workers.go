package workers

import (
	"context"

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
// que el cambio en la entrada. Si aplicar falla (por ejemplo, la base no responde), deja de
// repartir trabajo y devuelve ese error; los cambios ya aplicados quedan aplicados y el
// consumidor puede reenviar el lote, porque la operación es idempotente.
//
// Hoy procesa en secuencia, con un solo worker: es la LÍNEA BASE SECUENCIAL que exige el curso.
//
// TODO(T-INV-04): con workers > 1, repartir los cambios en paralelo como dice doc.go
// (hash(id) mod workers; cada worker con su canal, en orden de llegada; resultados[i] en su
// posición; cancelar el contexto al primer error). Con workers == 1 se sigue llamando a
// procesarSecuencial: es la línea base del benchmark y debe ser un bucle secuencial de verdad,
// sin goroutines ni canales. La prueba TestEquivalencia de workers_test.go debe seguir
// pasando, también con `go test -race`.
func Procesar(ctx context.Context, cambios []domain.Cambio, workers int, aplicar Aplicar) ([]domain.ResultadoCambio, error) {
	_ = Efectivos(workers, len(cambios)) // el reparto en paralelo lo usará (T-INV-04)
	return procesarSecuencial(ctx, cambios, aplicar)
}

// procesarSecuencial aplica los cambios uno por uno, en el orden de entrada.
func procesarSecuencial(ctx context.Context, cambios []domain.Cambio, aplicar Aplicar) ([]domain.ResultadoCambio, error) {
	resultados := make([]domain.ResultadoCambio, len(cambios))
	for i, cambio := range cambios {
		if err := ctx.Err(); err != nil {
			return nil, err
		}
		resultado, err := aplicar(ctx, cambio)
		if err != nil {
			return nil, err
		}
		resultados[i] = resultado
	}
	return resultados, nil
}
