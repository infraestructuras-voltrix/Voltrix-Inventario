# Evidencia Floci EKS · 2026-12-03T01:43:56-05:00

## Floci

```
NAME                    IMAGE               STATUS
voltrix-floci-floci-1   floci/floci:2.5.0   Up 19 hours (healthy)
```

## Clúster (aws eks describe-cluster)

```
---------------------------------------------------------------------------
|                             DescribeCluster                             |
+----------+--------------------------------------------------------------+
|  endpoint|  https://localhost:6500                                      |
|  estado  |  ACTIVE                                                      |
|  nombre  |  voltrix-inventario                                          |
|  rol     |  arn:aws:iam::000000000000:role/voltrix-inventario-cluster   |
|  version |  1.33                                                        |
+----------+--------------------------------------------------------------+
||                               subredes                                ||
|+-----------------------------------------------------------------------+|
||  subnet-e602af5a                                                      ||
||  subnet-02c86d3b                                                      ||
|+-----------------------------------------------------------------------+|
```

## Rol del clúster: políticas adjuntas

```
--------------------------------------------------------------------------------
|                           ListAttachedRolePolicies                           |
+------------------------------------------------------------------------------+
||                              AttachedPolicies                              ||
|+-------------------------------------------------+--------------------------+|
||                    PolicyArn                    |       PolicyName         ||
|+-------------------------------------------------+--------------------------+|
||  arn:aws:iam::aws:policy/AmazonEKSClusterPolicy |  AmazonEKSClusterPolicy  ||
|+-------------------------------------------------+--------------------------+|
```

## Usuario de despliegue: política en línea

```
{
    "Version": "2012-10-17",
    "Statement": [
        {
            "Action": "eks:DescribeCluster",
            "Effect": "Allow",
            "Resource": "arn:aws:eks:us-east-1:000000000000:cluster/voltrix-inventario",
            "Sid": "LeerSoloEsteCluster"
        }
    ]
}
```

## kubectl get nodes (contexto floci-inventario)

```
NAME                               STATUS   ROLES                  AGE   VERSION        INTERNAL-IP   EXTERNAL-IP   OS-IMAGE           KERNEL-VERSION   CONTAINER-RUNTIME
i-e4b0f81dfda73006a.ec2.internal   Ready    control-plane,master   7d    v1.33.1+k3s1   10.40.1.10    <none>        K3s v1.33.1+k3s1   7.3.6-arch1-1    containerd://2.0.5-k3s1
```

## kubectl get pods -A

```
NAMESPACE     NAME                                      READY   STATUS    RESTARTS       AGE
inventario    inventario-76694669f7-22x6b               1/1     Running   0              61s
inventario    inventario-76694669f7-kbnmw               1/1     Running   0              61s
inventario    postgres-0                                1/1     Running   0              61s
kube-system   coredns-697968c856-mqfkz                  1/1     Running   13 (18h ago)   7d
kube-system   local-path-provisioner-774c6665dc-pjxtq   1/1     Running   13 (18h ago)   7d
kube-system   metrics-server-6f4c6675d5-xtsbn           1/1     Running   13 (18h ago)   7d
```

## Inventario: pods (2 réplicas de la API y PostgreSQL)

```
NAME                          READY   STATUS    RESTARTS   AGE   IP           NODE                               NOMINATED NODE   READINESS GATES
inventario-76694669f7-22x6b   1/1     Running   0          62s   10.42.0.72   i-e4b0f81dfda73006a.ec2.internal   <none>           <none>
inventario-76694669f7-kbnmw   1/1     Running   0          62s   10.42.0.71   i-e4b0f81dfda73006a.ec2.internal   <none>           <none>
postgres-0                    1/1     Running   0          62s   10.42.0.74   i-e4b0f81dfda73006a.ec2.internal   <none>           <none>
```

## Inventario: Deployment y StatefulSet

```
NAME                         READY   UP-TO-DATE   AVAILABLE   AGE   CONTAINERS   IMAGES                                                                                             SELECTOR
deployment.apps/inventario   2/2     2            2           63s   api          ghcr.io/infraestructuras-voltrix/voltrix-inventario-api:47cf254d4005f69a5c7991b95164374d6d218c92   app.kubernetes.io/component=api,app.kubernetes.io/name=inventario

NAME                        READY   AGE   CONTAINERS   IMAGES
statefulset.apps/postgres   1/1     63s   postgres     postgres:16-alpine
```

## Inventario: Services y endpoints de la API

```
NAME         TYPE        CLUSTER-IP      EXTERNAL-IP   PORT(S)    AGE   SELECTOR
inventario   ClusterIP   10.100.197.24   <none>        8080/TCP   63s   app.kubernetes.io/component=api,app.kubernetes.io/name=inventario
postgres     ClusterIP   None            <none>        5432/TCP   63s   app.kubernetes.io/name=postgres

NAME               ADDRESSTYPE   PORTS   ENDPOINTS               AGE
inventario-f646h   IPv4          8080    10.42.0.71,10.42.0.72   63s
```

## Inventario: imagen desplegada

```
ghcr.io/infraestructuras-voltrix/voltrix-inventario-api:47cf254d4005f69a5c7991b95164374d6d218c92
```

## Inventario: ConfigMap y Secret (envFrom)

```
NAME                          DATA   AGE
configmap/inventario-config   11     64s
configmap/kube-root-ca.crt    1      66s

NAME                   TYPE     DATA   AGE
secret/inventario-db   Opaque   1      65s

$ kubectl get deployment inventario -o jsonpath='{.spec.template.spec.containers[?(@.name=="api")].envFrom}'
[{"configMapRef":{"name":"inventario-config"}},{"secretRef":{"name":"inventario-db"}}]

$ kubectl get configmap inventario-config -o jsonpath='{.data}'
{"ADMISION_MAX_CONCURRENTES":"32","DB_MAX_CONEXIONES":"4","LOG_NIVEL":"info","PGCONNECT_TIMEOUT":"1","PGDATABASE":"inventario","PGHOST":"postgres","PGPORT":"5432","PGSSLMODE":"disable","PGUSER":"inventario","PUERTO":"8080","WORKERS":"4"}

$ kubectl describe secret inventario-db   (solo claves y tamaños)
Data
====
PGPASSWORD:  32 bytes
```

## Inventario: PVC de PostgreSQL (local-path)

```
NAME              STATUS   VOLUME                                     CAPACITY   ACCESS MODES   STORAGECLASS   VOLUMEATTRIBUTESCLASS   AGE   VOLUMEMODE
data-postgres-0   Bound    pvc-aa8af680-9d1e-4a38-9482-590e945e37e0   1Gi        RWO            local-path     <unset>                 66s   Filesystem
```

## Inventario: consulta por port-forward

```
$ kubectl port-forward -n inventario svc/inventario 35553:8080
$ curl http://localhost:35553/health
{"estado":"disponible","baseDatos":"ok","version":"47cf254d4005f69a5c7991b95164374d6d218c92","tiempoActivoSeg":58}

HTTP 200
$ curl http://localhost:35553/activos?limit=1
{"datos":[{"id":"PL-001-BB-01","plantaId":"PL-001","tipo":"banco_baterias","estado":"operativo","capacidadNominalKw":30,"fechaInstalacion":"2025-03-14","actualizadoEn":"2026-11-19T13:00:00Z"}],"total":1270,"limit":1,"offset":0}

HTTP 200
```

## Inventario: reparto de peticiones entre las réplicas

```
$ kubectl run (curlimages/curl) → 20 × GET http://inventario.inventario.svc:8080/activos?limit=1
200 200 200 200 200 200 200 200 200 200 200 200 200 200 200 200 200 200 200 200 

$ kubectl logs -l app.kubernetes.io/name=inventario,app.kubernetes.io/component=api --prefix | grep '"msg":"petición"' | grep 6b110fb3-0000-4000-8000  (peticiones por réplica)
      9 [pod/inventario-76694669f7-22x6b/api]
     11 [pod/inventario-76694669f7-kbnmw/api]
```
