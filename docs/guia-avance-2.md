# Guía del segundo avance: operaciones por lote

Base común lista en el repositorio: tipos, reglas, puertos y pruebas. Cada tarjeta del Trello
completa una pieza **sin tocar las de los demás**, así se puede trabajar en paralelo.

## Lo que ya está hecho (no hay que reescribirlo)

| Archivo | Qué trae |
|---|---|
| `app/business/domain/lotes.go` | `Cambio`, `ResultadoCambio`, `ResultadoLote`, `ResultadoConsulta`, los 6 resultados, `PuedeTransicionar`, **`Decidir`** (regla de orden temporal y transiciones), `Resumir`, `ValidarIDs`, `ValidarCambios`, códigos `LOTE_FUERA_DE_RANGO` e `IDS_REPETIDOS` |
| `app/business/services/puertos.go` | Puerto `RepositorioLotes` (`BuscarActivos`, `AplicarCambio`) |
| `app/business/services/lotes.go` | Caso de uso **completo**: `Consultar` (orden de entrada, desconocidos aparte, una sola consulta) y `ActualizarEstados` (valida todo antes de escribir, usa los workers, arma resumen, duración y workers) |
| `app/business/workers/workers.go` | `Procesar` con la **línea base secuencial** y `Efectivos` |
| `app/infrastructure/lotes.go` | Repositorio `Lotes` con los métodos declarados y el SQL a escribir descrito paso a paso |
| `app/main.go`, `app/api/servidor.go` | `Lotes` ya conectado en `Dependencias` |
| `*_test.go` | Pruebas del dominio, del servicio (con dobles) y `TestEquivalencia` de los workers |

## Qué falta y dónde

| Tarjeta | Archivo(s) | Qué hacer | Cómo saber que está bien |
|---|---|---|---|
| **HU-INV-04** Consulta por lote | `infrastructure/lotes.go` → `BuscarActivos`; `api/` → manejador `POST /activos/consulta` | `WHERE id = ANY($1)` con `pq.Array`; manejador que decodifica `{ids}` con `LeerJSON`, llama `d.Lotes.Consultar` y responde `{encontrados, desconocidos}`; registrarlo en `registrarRutas` y **quitar su fila de `ejemplos.go`** | Prueba de integración del repositorio; prueba del manejador (como `catalogo_test.go`); `scripts/demo` con un lote mixto |
| **T-INV-03** AplicarCambio | `infrastructure/lotes.go` → `AplicarCambio` | Transacción corta con `SELECT … FOR UPDATE`, `domain.Decidir`, `UPDATE` solo si es `actualizado` | Prueba de integración: los 6 resultados y dos llamadas concurrentes al mismo activo |
| **HU-INV-05** Actualizaciones de estado | `api/` → manejador `POST /activos/actualizaciones-estado` | Decodificar `{cambios}`, llamar `d.Lotes.ActualizarEstados`, responder `ResultadoLote`; quitar su fila de `ejemplos.go` | Prueba del manejador; demo con el ejemplo `telemetria` del contrato |
| **T-INV-04** Pool de workers | `business/workers/workers.go` → `Procesar` | Reparto `hash(id) mod N` (ver `doc.go` y el `TODO`) | `go test -race ./app/business/workers` (**`TestEquivalencia` ya escrita**) |
| **T-INV-05** Benchmark preliminar | `business/workers/` → `workers_bench_test.go` | `BenchmarkProcesar` con 1, 2, 4 y 8 workers usando el doble con demora de `workers_test.go` | `go test -bench . ./app/business/workers`; tabla en el DAS §4 |
| **HU-INV-06** Consistencia | pruebas | Equivalencia 1 vs N y concurrencia sobre el mismo activo (con T-INV-03 y T-INV-04) | Criterios de la tarjeta |

## Reglas que ya resuelve la base (no repetirlas en el manejador)

- Límite del lote (1–200 ids, 1–100 cambios), repetidos, formato de id, estado, origen por
  defecto `telemetria`: `domain.ValidarIDs` / `domain.ValidarCambios`.
- `actualizadoEn` sin zona horaria: lo rechaza la decodificación JSON de `time.Time`
  (exige RFC 3339) y `LeerJSON` lo convierte en 400.
- Errores: devolver los de dominio tal cual; `ResponderError` decide el código HTTP.

## Cómo probar localmente sin instalar Go

```bash
docker run --rm -e GOFLAGS=-buildvcs=false -v "$PWD":/src -w /src golang:1.27 go test -race ./app/...
docker run --rm -v "$PWD":/src -w /src golangci/golangci-lint:v2.15.0 golangci-lint run ./...
```
