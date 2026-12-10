package workers

import (
	"context"
	"fmt"
	"testing"
	"time"

	"voltrix/inventario/app/business/domain"
)

// BenchmarkProcesar mide el reparto con una latencia fija por cambio que simula la espera de
// PostgreSQL, para que el resultado sea reproducible.
func BenchmarkProcesar(b *testing.B) {
	const latencia = 100 * time.Microsecond
	aplicar := func(_ context.Context, c domain.Cambio) (domain.ResultadoCambio, error) {
		time.Sleep(latencia)
		return domain.ResultadoCambio{ID: c.ID, Resultado: domain.ResultadoActualizado}, nil
	}
	for _, n := range []int{1000, 10000, 50000} {
		lote := make([]domain.Cambio, n)
		for i := range lote {
			lote[i] = domain.Cambio{ID: fmt.Sprintf("PL-001-PS-%05d", i), Estado: "en_mantenimiento"}
		}
		for _, w := range []int{1, 2, 4, 8, 16} {
			b.Run(fmt.Sprintf("cambios=%d/workers=%d", n, w), func(b *testing.B) {
				for b.Loop() {
					if _, _, err := Procesar(context.Background(), lote, w, aplicar); err != nil {
						b.Fatal(err)
					}
				}
			})
		}
	}
}
