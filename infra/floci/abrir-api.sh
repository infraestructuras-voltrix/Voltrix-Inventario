#!/usr/bin/env bash
# Abre la API desplegada en Floci para usarla desde esta máquina, con `kubectl proxy`.
#
# A diferencia de `kubectl port-forward svc/inventario` (que se pega a UN pod y se corta si ese
# pod se reemplaza), el proxy pasa por el API server de Kubernetes y cada petición va al Service,
# que elige una réplica lista. Por eso sigue respondiendo si se borra un pod y reparte las
# peticiones entre las 2 réplicas.
#
# Uso:  infra/floci/abrir-api.sh            (puerto 18096; Ctrl+C para cerrar)
#       PUERTO_PROXY=18100 infra/floci/abrir-api.sh
set -euo pipefail

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "$DIR/entorno.sh"

PUERTO_PROXY="${PUERTO_PROXY:-18096}"
NAMESPACE="${NAMESPACE:-inventario}"
URL="http://localhost:${PUERTO_PROXY}/api/v1/namespaces/${NAMESPACE}/services/inventario:8080/proxy"

kubectl get service -n "$NAMESPACE" inventario >/dev/null

cat <<EOF
API de Inventario en Floci (Ctrl+C para cerrar):

  $URL

En otra terminal:
  export DEMO_URL=$URL
  curl \$DEMO_URL/health
  python -m scripts.demo.criterios --hu 01 --sin-parar-bd

EOF
exec kubectl proxy --port="$PUERTO_PROXY"
