package infrastructure

import (
	"context"
	"database/sql"
	"errors"

	"voltrix/inventario/app/business/domain"
)

// Lotes implementa services.RepositorioLotes: la consulta por lote de HU-INV-04 y el cambio de
// estado con bloqueo de fila que usa el pool de workers (T-INV-03).
//
// Mientras sus métodos devuelvan errNoImplementado, las rutas POST /activos/consulta y
// POST /activos/actualizaciones-estado siguen siendo las de demostración (app/api/ejemplos.go):
// cada historia registra su ruta real cuando su parte de aquí esté lista.
type Lotes struct {
	DB *sql.DB
}

var errNoImplementado = errors.New("operación de lotes no implementada")

// BuscarActivos devuelve los activos que existen entre ids, en cualquier orden.
//
// TODO(HU-INV-04):
//   - UNA sola consulta: SELECT id, planta_id, tipo, estado, capacidad_nominal_kw,
//     fecha_instalacion, actualizado_en FROM activos WHERE id = ANY($1), con pq.Array(ids)
//     (import "github.com/lib/pq").
//   - Leer cada fila con leerActivo (catalogo.go) y pasar los errores por traducirError.
//   - Prueba de integración en lotes_integration_test.go (ver catalogo_integration_test.go):
//     un lote mixto devuelve solo los existentes; 200 ids en una consulta.
func (l Lotes) BuscarActivos(_ context.Context, _ []string) ([]domain.Activo, error) {
	return nil, errNoImplementado
}

// AplicarCambio aplica un cambio en su propia transacción corta y devuelve el resultado con el
// estado vigente después de procesarlo.
//
// TODO(T-INV-03), en una transacción (BeginTx; defer Rollback; Commit):
//  1. SELECT estado, actualizado_en FROM activos WHERE id = $1 FOR UPDATE
//     sql.ErrNoRows → devolver {ID, Resultado: domain.ResultadoDesconocido} sin error.
//  2. resultado := domain.Decidir(domain.EstadoVigente{...}, cambio)
//     PostgreSQL guarda microsegundos: comparar con cambio.ActualizadoEn.Truncate(time.Microsecond).
//  3. Solo si resultado == domain.ResultadoActualizado:
//     UPDATE activos SET estado = $2, actualizado_en = $3 WHERE id = $1
//  4. Commit y devolver {ID, Resultado, EstadoVigente, ActualizadoEn} con el estado que quedó.
//     Errores por traducirError (una base caída debe llegar como domain.ErrNoDisponible → 503).
//
// El bloqueo de fila es lo que mantiene la consistencia cuando dos réplicas (Floci) o dos
// lotes concurrentes tocan el mismo activo: gana el evento válido más reciente (HU-INV-06).
// Prueba de integración: dos AplicarCambio concurrentes sobre el mismo activo.
func (l Lotes) AplicarCambio(_ context.Context, _ domain.Cambio) (domain.ResultadoCambio, error) {
	return domain.ResultadoCambio{}, errNoImplementado
}
