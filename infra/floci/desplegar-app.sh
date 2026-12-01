#!/usr/bin/env bash
# Despliega la API de Inventario (2 réplicas) y su PostgreSQL en el clúster EKS de Floci (T-INV-07):
#   1. crea el namespace inventario y, si aún no existe, el Secret inventario-db con una
#      contraseña aleatoria (no se versiona y no cambia en los redespliegues);
#   2. aplica los manifiestos numerados de deploy/kubernetes/ (NN-*.yaml);
#   3. espera a que PostgreSQL y la API terminen su rollout y muestra pods, Services y PVC.
# Es idempotente: se puede ejecutar de nuevo para aplicar cambios de los manifiestos o de imagen.
#
# Requisitos: el clúster creado con infra/floci/crear.sh y kubectl.
#
# Uso:  infra/floci/desplegar-app.sh
#       IMAGEN_API=ghcr.io/infraestructuras-voltrix/voltrix-inventario-api:<commit> infra/floci/desplegar-app.sh
# Para quitarla: infra/floci/quitar-app.sh
set -euo pipefail

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "$DIR/entorno.sh"

MANIFIESTOS="$(cd "$DIR/../../deploy/kubernetes" && pwd)"
NAMESPACE=inventario
SECRETO=inventario-db
# Vacía = la imagen fijada en 30-api.yaml (SHA de main en GHCR).
IMAGEN_API="${IMAGEN_API:-}"

kubectl get nodes >/dev/null || { echo "kubectl no llega al clúster: ejecute infra/floci/crear.sh"; exit 1; }

echo "==> Namespace $NAMESPACE"
kubectl apply --server-side --field-manager=desplegar-app -f "$MANIFIESTOS/00-namespace.yaml"

echo "==> Secret $SECRETO"
if kubectl get secret "$SECRETO" -n "$NAMESPACE" >/dev/null 2>&1; then
  echo "ya existe; se conserva la contraseña (PostgreSQL se inicializó con ella)"
else
  contrasena="$(head -c 24 /dev/urandom | base64 | tr '+/' '-_' | tr -d '=')"
  kubectl create secret generic "$SECRETO" -n "$NAMESPACE" \
    --from-literal=PGPASSWORD="$contrasena" --dry-run=client -o yaml |
    kubectl label --local -f - app.kubernetes.io/part-of=voltrix-inventario -o yaml |
    kubectl apply --server-side --field-manager=desplegar-app -f -
fi

echo "==> Manifiestos de deploy/kubernetes${IMAGEN_API:+ (imagen de la API: $IMAGEN_API)}"
# Solo los numerados: secret.example.yaml queda fuera. Con IMAGEN_API se reemplaza la
# imagen de la API al vuelo, sin editar 30-api.yaml.
# Server-side apply: el API server calcula los cambios campo por campo, así que reaplicar sin
# cambios no toca nada (con el apply clásico el StatefulSet salía siempre "configured" por los
# campos que el servidor agrega a volumeClaimTemplates). --force-conflicts: este script es el
# dueño de estos objetos.
for archivo in "$MANIFIESTOS"/[0-9][0-9]-*.yaml; do
  echo "---"
  cat "$archivo"
done |
  if [[ -n "$IMAGEN_API" ]]; then
    sed -E "s#^([[:space:]]*image:[[:space:]]*)[^[:space:]]*/voltrix-inventario-api:[^[:space:]]*#\1$IMAGEN_API#"
  else
    cat
  fi |
  kubectl apply --server-side --force-conflicts --field-manager=desplegar-app -f -

echo "==> Esperando a PostgreSQL"
kubectl rollout status statefulset/postgres -n "$NAMESPACE" --timeout=5m
echo "==> Esperando a la API (2 réplicas)"
kubectl rollout status deployment/inventario -n "$NAMESPACE" --timeout=5m

echo "==> Estado del despliegue"
kubectl get pods,svc,pvc -n "$NAMESPACE" -o wide

echo
echo "Listo. Para probar la API desde esta máquina (otra terminal):"
echo "  source infra/floci/entorno.sh"
echo "  kubectl port-forward -n $NAMESPACE svc/inventario 18095:8080"
echo "  curl http://localhost:18095/health"
