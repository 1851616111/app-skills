# Weaclaw ArgoCD Example

## Example App Output

```text
$ argocd app get argocd/weaclaw-frontend
Name:               argocd/weaclaw-frontend
Project:            default
Server:             https://kubernetes.default.svc
Namespace:          weaclaw
URL:                https://qa-argo.weajp.com/applications/weaclaw-frontend
Source:
- Repo:             https://github.com/lth2015/weaclaw.git
  Target:           HEAD
  Path:             deploy/k8s/argocd/apps/frontend-qa
SyncWindow:         Sync Allowed
Sync Policy:        Manual
Sync Status:        Synced to HEAD (623eeec)
Health Status:      Healthy
```

## Example GitOps Path

Local reference path:

`D:\workspace\go\src\github.com\lth2015\weaclaw\deploy\k8s\argocd\apps\frontend-qa`

Observed structure:

- `Chart.yaml`
- `values.yaml`
- `configs/`
- `templates/`

## Example `values.yaml`

Key fields in this example:

- `namespace`
- `replicaCount`
- `image.repository`
- `image.tag`
- `service.port`
- `configFile`

This suggests the common first-pass update flow is:

1. resolve the app's repo and path from ArgoCD
2. open `values.yaml`
3. inspect `configs/` when a config map or env file is involved
4. edit only the files under the ArgoCD source path
5. stop after Git changes unless the user explicitly asks for a PR or sync
