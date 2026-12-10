// Package services es la capa de lógica de negocio: casos de uso del catálogo, validaciones de
// tipos, estados y orden temporal, y coordinación de los lotes con el pool de app/business/workers.
//
// No conoce HTTP ni SQL. Lo que necesita de la capa de acceso a datos lo declara como
// interfaces (puertos) en este archivo; app/infrastructure las implementa y
// app/main.go conecta una con otra. En las pruebas se reemplazan por dobles.
package services

import (
	"context"

	"voltrix/inventario/app/business/domain"
)

// VerificadorBaseDatos comprueba que la base de datos responde.
type VerificadorBaseDatos interface {
	Verificar(ctx context.Context) error
}

// RepositorioCatalogo consulta plantas y activos. Buscar devuelve un error de categoría
// domain.ErrNoEncontrado si el identificador no existe.
type RepositorioCatalogo interface {
	ListarPlantas(ctx context.Context, filtro domain.FiltroPlantas, pagina domain.Paginacion) (domain.Pagina[domain.Planta], error)
	BuscarPlanta(ctx context.Context, id string) (domain.DetallePlanta, error)
	ListarActivos(ctx context.Context, filtro domain.FiltroActivos, pagina domain.Paginacion) (domain.Pagina[domain.Activo], error)
	BuscarActivo(ctx context.Context, id string) (domain.Activo, error)
}

// RepositorioLotes es lo que necesitan las operaciones por lote (HU-INV-04 y HU-INV-05).
// Lo implementa infrastructure.Lotes.
type RepositorioLotes interface {
	// BuscarActivos devuelve los activos que existen entre ids, en cualquier orden, con UNA sola
	// consulta (WHERE id = ANY($1)). Los que no existen simplemente no vienen.
	BuscarActivos(ctx context.Context, ids []string) ([]domain.Activo, error)

	// AplicarCambio aplica un cambio en su propia transacción corta: bloquea la fila con
	// SELECT … FOR UPDATE, decide con domain.Decidir y solo escribe si el resultado es
	// domain.ResultadoActualizado. Si el activo no existe devuelve domain.ResultadoDesconocido
	// (no es un error). El resultado lleva el estado vigente después de procesar el cambio.
	AplicarCambio(ctx context.Context, cambio domain.Cambio) (domain.ResultadoCambio, error)
}

// RepositorioAltas registra recursos nuevos en el catálogo (HU-INV-03). Lo implementa
// infrastructure.Altas.
type RepositorioAltas interface {
	// InsertarActivo guarda el activo y lo devuelve como quedó en la base. Devuelve un error de
	// categoría domain.ErrDuplicado si el id ya existe y domain.ErrPlantaDesconocida si la
	// planta no existe.
	InsertarActivo(ctx context.Context, activo domain.Activo) (domain.Activo, error)
	// InsertarPlanta guarda la planta y la devuelve como quedó en la base. Devuelve un error de
	// categoría domain.ErrDuplicado si el id ya existe.
	InsertarPlanta(ctx context.Context, planta domain.Planta, capacidadDeclarada bool) (domain.Planta, error)
}

// Cada historia de usuario nueva agrega aquí el puerto de su repositorio.
