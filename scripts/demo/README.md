# Demo del Inventario de Activos

Arnés de demostración de la tarjeta T-INV-09. Equipos falsos (Telemetría, Reportes, Pronóstico y
Mantenimiento) consultan la API con su `X-Equipo-Consumidor`, y cada criterio de aceptación se
comprueba contra el servicio real (✓/✗). Se ejecuta desde la raíz del repositorio.

## Instalar

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r scripts/demo/requirements.txt
```

## En local (docker compose)

```bash
cp .env.example .env   # y completar POSTGRES_PASSWORD
docker compose up -d --build --wait

python -m scripts.demo                          # guion por escenas con los equipos falsos
python -m scripts.demo.criterios --hu 01        # HU-INV-01: plantas
python -m scripts.demo.criterios --hu 02        # HU-INV-02: activos
python -m scripts.demo.criterios --hu 03        # HU-INV-03: altas de plantas y activos
python -m scripts.demo.criterios --hu 04        # HU-INV-04: consulta por lote
python -m scripts.demo.criterios --hu 05        # HU-INV-05: cambios de estado en lote
python -m scripts.demo.criterios --hu 06        # HU-INV-06: mismo lote con 1 y 8 workers, carrera
python -m scripts.demo.criterios --hu 07        # HU-INV-07: sobrecarga, recuperación y logs
python -m scripts.demo.criterios --hu 08 --url … # HU-INV-08: EC2 y Floci (ver abajo)
python -m scripts.demo.criterios --hu 01 --solo 3,4
```

Con el compose local, la demo muestra la evidencia en PostgreSQL (`docker compose exec db psql`),
lee los registros de la API y, en el criterio del 503, detiene `db` y la vuelve a iniciar al
terminar. Use `--sin-parar-bd` para saltarse ese criterio. Si el compose usa otro proyecto u
otros archivos, indíquelos con `--compose-proyecto NOMBRE` y `--compose-archivo RUTA` (se puede
repetir, por ejemplo para un override de puertos).

Ejecute la HU-INV-03 sobre una base de pruebas. Las altas quedan guardadas con el prefijo único
`DEMO-03-` que se muestra al final de cada corrida.

La HU-INV-05 y la escena «Telemetría reporta fallas» crean su propia planta y sus propios activos
para cada ejecución. Muestran el estado y la versión de las filas en PostgreSQL antes del lote,
después del lote y tras el reenvío. Los datos de la corrida se eliminan al terminar. La demo por
criterios de esta HU requiere el compose local para preparar los datos y consultar la evidencia.

La demo de HU-INV-04 recorre los 7 criterios de `POST /activos/consulta`. En el criterio 6
activa `log_statement = 'all'` en PostgreSQL solo durante la petición de 200 ids (con
`ALTER SYSTEM` y `pg_reload_conf`, sin reiniciar) y lo restaura al terminar. Entre dos marcas
de psql, cuenta en el log de `db` las sentencias que ejecutó la API: debe haber una sola sobre
`activos`, con `id = ANY($1)`. El criterio 7 busca en el log de la API la línea con
`equipo-2` y el `X-Request-Id` de la corrida. Contra la EC2, ese log se lee con
`--ssh ubuntu@host --ssh-llave llave.pem`, y los criterios 1 a 6 se envían como `equipo-1`
para no mezclarse con las llamadas reales de Telemetría.

La demo de HU-INV-07 envía una ráfaga de hasta tres tandas de 48 peticiones, comprueba los
`503` al detener PostgreSQL y contrasta el contenedor y la hora de arranque de la API antes y
después de recuperar la base. También muestra los logs JSON que corresponden a los
`X-Request-Id` de la corrida. Estos comandos levantan el compose con dos cupos de admisión
para reproducir la sobrecarga en local.

```powershell
$env:INVENTARIO_MAX_CONCURRENCIA = '2'
docker compose up -d --build --wait
.\.venv\Scripts\python.exe -m scripts.demo.criterios --hu 07 --rapido
```

## Contra EC2

```bash
python -m scripts.demo.criterios --hu 02 --url http://inventario-voltrix.duckdns.org:7060
DEMO_URL=http://inventario-voltrix.duckdns.org:7060 python -m scripts.demo
```

Fuera de local no hay acceso a la base de datos, así que la evidencia en PostgreSQL y el criterio
del 503 aparecen como "omitido", con su motivo, y no cuentan como fallo.

Ojo: las HU-01 y 02 y el guion por escenas envían las cabeceras de los equipos falsos
(`equipo-2`, `equipo-4`…). Contra la EC2 eso se mezcla en los logs con el consumo real de esos
equipos, que es la evidencia de T-INV-11. Para mostrar la EC2, mejor la HU-08, que usa
`equipo-1`.

## HU-INV-08: EC2 y Floci

```bash
URL=http://inventario-voltrix.duckdns.org:7060
python -m scripts.demo.criterios --hu 08 --url $URL                       # solo lo visible desde fuera
python -m scripts.demo.criterios --hu 08 --url $URL \
  --ssh ubuntu@inventario-voltrix.duckdns.org --ssh-llave <llave>          # + swap, memoria, puertos y volumen
source infra/floci/entorno.sh
python -m scripts.demo.criterios --hu 08 --floci --solo 5,6               # Floci: 2 réplicas, envFrom, escritura entre réplicas
```

Todas las peticiones de esta historia van con `X-Equipo-Consumidor: equipo-1`. Por SSH solo se
leen datos (`swapon`, `free`, `docker inspect`, `docker stats`, `ss`). En Floci, el criterio 6
escribe el estado de `PL-001-PS-07` por una réplica, lo lee por la otra y lo deja como estaba, y
borra un pod de la API para ver que se recrea (`--sin-borrar-pod` para saltarlo). Sin `--ssh` o
`--floci`, esas comprobaciones salen como omitidas. Con `--floci` y sin `--url` ni `DEMO_URL`,
la demo abre su propio `kubectl proxy` hacia el Service de Floci y lo usa como URL de la API. Si la
terminal no cargó `infra/floci/entorno.sh` (en fish no se puede: es de bash), la demo pone esas
mismas variables (`KUBECONFIG`, `AWS_ENDPOINT_URL`, credenciales de Floci) para sus `kubectl`.

Códigos de salida: `0` si todo sale ✓, `1` si alguna comprobación da ✗ y `2` si no se pudo
ejecutar (la API no responde o se pidió una historia aún no implementada).
