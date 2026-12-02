# Evidencia Floci EKS · 2026-12-01T16:27:58-05:00

## Floci

```
NAME                    IMAGE               STATUS
voltrix-floci-floci-1   floci/floci:2.5.0   Up 11 hours (healthy)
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
NAME                               STATUS   ROLES                  AGE     VERSION        INTERNAL-IP   EXTERNAL-IP   OS-IMAGE           KERNEL-VERSION   CONTAINER-RUNTIME
i-e4b0f81dfda73006a.ec2.internal   Ready    control-plane,master   5d15h   v1.33.1+k3s1   10.40.1.10    <none>        K3s v1.33.1+k3s1   7.3.6-arch1-1    containerd://2.0.5-k3s1
```

## kubectl get pods -A

```
NAMESPACE     NAME                                      READY   STATUS    RESTARTS       AGE
inventario    inventario-66f8b75b45-hm2d7               1/1     Running   0              2m19s
inventario    inventario-66f8b75b45-nsf25               1/1     Running   0              3m29s
inventario    postgres-0                                1/1     Running   0              102s
kube-system   coredns-697968c856-mqfkz                  1/1     Running   12 (10h ago)   5d15h
kube-system   local-path-provisioner-774c6665dc-pjxtq   1/1     Running   12 (10h ago)   5d15h
kube-system   metrics-server-6f4c6675d5-xtsbn           1/1     Running   12 (10h ago)   5d15h
```

## Inventario: pods (2 réplicas de la API y PostgreSQL)

```
NAME                          READY   STATUS    RESTARTS   AGE     IP           NODE                               NOMINATED NODE   READINESS GATES
inventario-66f8b75b45-hm2d7   1/1     Running   0          2m20s   10.42.0.55   i-e4b0f81dfda73006a.ec2.internal   <none>           <none>
inventario-66f8b75b45-nsf25   1/1     Running   0          3m30s   10.42.0.50   i-e4b0f81dfda73006a.ec2.internal   <none>           <none>
postgres-0                    1/1     Running   0          103s    10.42.0.56   i-e4b0f81dfda73006a.ec2.internal   <none>           <none>
```

## Inventario: Deployment y StatefulSet

```
NAME                         READY   UP-TO-DATE   AVAILABLE   AGE     CONTAINERS   IMAGES                                                                                             SELECTOR
deployment.apps/inventario   2/2     2            2           3m30s   api          ghcr.io/infraestructuras-voltrix/voltrix-inventario-api:efbdf24f08a5e7e6cd6abe357af04f2ae80ea423   app.kubernetes.io/component=api,app.kubernetes.io/name=inventario

NAME                        READY   AGE     CONTAINERS   IMAGES
statefulset.apps/postgres   1/1     3m30s   postgres     postgres:16-alpine
```

## Inventario: Services y endpoints de la API

```
NAME         TYPE        CLUSTER-IP      EXTERNAL-IP   PORT(S)    AGE     SELECTOR
inventario   ClusterIP   10.100.18.249   <none>        8080/TCP   3m31s   app.kubernetes.io/component=api,app.kubernetes.io/name=inventario
postgres     ClusterIP   None            <none>        5432/TCP   3m31s   app.kubernetes.io/name=postgres

NAME               ADDRESSTYPE   PORTS   ENDPOINTS               AGE
inventario-qwgkm   IPv4          8080    10.42.0.50,10.42.0.55   3m31s
```

## Inventario: PVC de PostgreSQL (local-path)

```
NAME              STATUS   VOLUME                                     CAPACITY   ACCESS MODES   STORAGECLASS   VOLUMEATTRIBUTESCLASS   AGE     VOLUMEMODE
data-postgres-0   Bound    pvc-dda80487-c0d4-49c2-8729-7c789520407f   1Gi        RWO            local-path     <unset>                 3m31s   Filesystem
```

## Inventario: consulta por port-forward

```
$ kubectl port-forward -n inventario svc/inventario 34893:8080
$ curl http://localhost:34893/health
{"estado":"disponible","baseDatos":"ok","version":"efbdf24f08a5e7e6cd6abe357af04f2ae80ea423","tiempoActivoSeg":199}

HTTP 200
$ curl http://localhost:34893/activos?limit=1
{"datos":[{"id":"PL-001-BB-01","plantaId":"PL-001","tipo":"banco_baterias","estado":"operativo","capacidadNominalKw":30,"fechaInstalacion":"2025-03-14","actualizadoEn":"2026-11-19T13:00:00Z"}],"total":1270,"limit":1,"offset":0}

HTTP 200
```

## Inventario: reparto de peticiones entre las réplicas

```
$ kubectl run (curlimages/curl) → 20 × GET http://inventario.inventario.svc:8080/activos?limit=1
200 200 200 200 200 200 200 200 200 200 200 200 200 200 200 200 200 200 200 200 

$ kubectl logs -l app.kubernetes.io/name=inventario,app.kubernetes.io/component=api --prefix | grep '"msg":"petición"' | grep evidencia-1796160483  (peticiones por réplica)
      8 [pod/inventario-66f8b75b45-hm2d7/api]
     12 [pod/inventario-66f8b75b45-nsf25/api]
```
