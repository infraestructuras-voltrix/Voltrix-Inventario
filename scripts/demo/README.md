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
python -m scripts.demo.criterios --hu 05        # HU-INV-05: cambios de estado en lote
python -m scripts.demo.criterios --hu 07        # HU-INV-07: sobrecarga, recuperación y logs
python -m scripts.demo.criterios --hu 01 --solo 3,4
```

Con el compose local, la demo muestra la evidencia en PostgreSQL (`docker compose exec db psql`),
lee los registros de la API y, en el criterio del 503, detiene `db` y la vuelve a iniciar al
terminar. Use `--sin-parar-bd` para saltarse ese criterio. Si el compose usa otro proyecto u
otros archivos, indíquelos con `--compose-proyecto NOMBRE` y `--compose-archivo RUTA` (se puede
repetir, por ejemplo para un override de puertos).

La HU-INV-05 y la escena «Telemetría reporta fallas» crean su propia planta y sus propios activos
para cada ejecución. Muestran el estado y la versión de las filas en PostgreSQL antes del lote,
después del lote y tras el reenvío. Los datos de la corrida se eliminan al terminar. La demo por
criterios de esta HU requiere el compose local para preparar los datos y consultar la evidencia.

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
python -m scripts.demo.criterios --hu 02 --url http://<ip-ec2>:8080
DEMO_URL=http://<ip-ec2>:8080 python -m scripts.demo
```

Fuera de local no hay acceso a la base de datos, así que la evidencia en PostgreSQL y el criterio
del 503 aparecen como "omitido", con su motivo, y no cuentan como fallo.

Códigos de salida: `0` si todo sale ✓, `1` si alguna comprobación da ✗ y `2` si no se pudo
ejecutar (la API no responde o se pidió una historia aún no implementada).
