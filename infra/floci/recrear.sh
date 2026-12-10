#!/usr/bin/env bash
# Recrea Inventario en Floci con un solo comando, desde el IaC del repositorio:
#   1. crear.sh ......... Floci + VPC, IAM mínimo y clúster EKS (Terraform)
#   2. desplegar-app.sh . namespace, Secret, ConfigMap, PostgreSQL y API con 2 réplicas
#   3. comprobación ..... 2/2 réplicas Ready, 2 endpoints en el Service y /health por el Service
# Es idempotente: con el clúster ya creado, Terraform y kubectl no cambian nada y solo se repite
# la comprobación. Con --limpio, antes borra todo (destruir.sh --todo: clúster, IAM, VPC, Floci y
# sus volúmenes, incluidos los datos de PostgreSQL), para ensayar la recreación desde cero.
#
# Requisitos: Docker en modo root, AWS CLI v2, kubectl y curl; puertos 4566 y 6500 libres.
#
# Uso:  infra/floci/recrear.sh
#       infra/floci/recrear.sh --limpio
#       IMAGEN_API=ghcr.io/infraestructuras-voltrix/voltrix-inventario-api:<commit> infra/floci/recrear.sh
set -euo pipefail

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

limpio=false
for argumento in "$@"; do
  case "$argumento" in
    --limpio) limpio=true ;;
    -h | --help) sed -n '2,/^set -euo/{/^set -euo/d;s/^# \{0,1\}//;p;}' "$0"; exit 0 ;;
    *) echo "Error: argumento desconocido: $argumento (ver --help)" >&2; exit 1 ;;
  esac
done

for comando in docker aws kubectl curl; do
  command -v "$comando" >/dev/null || { echo "Error: falta '$comando' en el PATH" >&2; exit 1; }
done

inicio=$SECONDS
if $limpio; then
  echo "==> Borrando la instalación anterior (destruir.sh --todo)"
  "$DIR/destruir.sh" --todo
fi

"$DIR/crear.sh"
creado=$SECONDS
"$DIR/desplegar-app.sh"
desplegado=$SECONDS

source "$DIR/entorno.sh"
NAMESPACE=inventario

echo
echo "==> Comprobando el despliegue"
listas=""
for _ in $(seq 1 30); do
  listas=$(kubectl get deployment inventario -n "$NAMESPACE" -o jsonpath='{.status.readyReplicas}')
  [[ "$listas" == 2 ]] && break
  sleep 2
done
[[ "$listas" == 2 ]] || { echo "Error: la API tiene ${listas:-0}/2 réplicas Ready" >&2; exit 1; }
echo "API: 2/2 réplicas Ready"

endpoints=$(kubectl get endpointslices -n "$NAMESPACE" -l kubernetes.io/service-name=inventario \
  -o jsonpath='{range .items[*].endpoints[?(@.conditions.ready==true)]}x{end}')
[[ ${#endpoints} -eq 2 ]] || { echo "Error: el Service tiene ${#endpoints} endpoints listos (se esperaban 2)" >&2; exit 1; }
echo "Service inventario: 2 endpoints listos"

# Por el proxy del API server: la petición entra al Service, que elige una réplica lista.
salud=$(kubectl get --raw "/api/v1/namespaces/$NAMESPACE/services/inventario:8080/proxy/health")
[[ "$salud" == *'"baseDatos":"ok"'* ]] || { echo "Error: /health respondió $salud" >&2; exit 1; }
echo "/health por el Service: $salud"

echo
echo "Listo en $((SECONDS - inicio)) s (clúster $((creado - inicio)) s, aplicación $((desplegado - creado)) s)."
echo
echo "Siguientes pasos (desde la raíz del repositorio):"
echo "  source infra/floci/entorno.sh                                  # kubectl y aws contra Floci"
echo "  python -m scripts.demo.criterios --hu 08 --floci --solo 5,6    # réplicas, persistencia, borrado de un pod"
echo "  infra/floci/abrir-api.sh                                       # la API en http://localhost:18096/..."
echo "Destruir: infra/floci/destruir.sh [--todo]"
