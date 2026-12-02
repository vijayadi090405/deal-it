# Release and deployment plan

## Local development

Use `run.bat` on Windows or `./run.sh` on macOS/Linux. Default bind is loopback (`127.0.0.1:8787`), and SQLite keeps local observations. Store provider keys in `.env`, not source control.

## CI pipeline

`Jenkinsfile` covers source checkout, Python compilation/unit tests, Maven/JUnit 5 unit tests, optional SonarQube scanning, container builds and source-artifact archiving. Configure Jenkins agents with Python 3.10+, Java 17+, Maven 3.9+, Docker and SonarScanner. Configure the SonarQube server in Jenkins under the name `SonarQube`; supply `SONAR_HOST_URL` to enable the stage. Set up test-result publishing to match your Jenkins environment before treating JUnit XML as a release gate.

## Docker

```bash
cp .env.example .env
# Add optional keys to .env, then:
docker compose up --build
```

Open `http://127.0.0.1:8787`. The Python app calls the Java ranking service over the Compose network. The named volume `dealit-data` keeps SQLite state across container restarts.

## Kubernetes

Build/tag/push `dealit/app:1.2.0` and `dealit/ranking-service:1.0.0` to a registry reachable by your cluster, then update `image` values in `k8s/*.yaml`. Create the optional provider secret and apply ranking first:

```bash
kubectl create secret generic dealit-secret \
  --from-literal=OPENAI_API_KEY='<your-key>' \
  --from-literal=SERPAPI_API_KEY='<your-key>'
# Omit secret values you do not use. Prefer a secret manager in production.
kubectl apply -f k8s/ranking-service.yaml
kubectl apply -f k8s/app.yaml
kubectl port-forward service/dealit-app 8787:80
```

The manifests are a teaching baseline, not a production-hardened Internet deployment. Before public exposure, add TLS/Ingress, authentication, network policies, managed secret storage, resource/capacity testing, backups, log aggregation and a security review. Never run Flask's development server as a public production endpoint.

## Rollback and verification

For a release, record image tags, run all tests, check `/api/health`, search a known product, verify data source labelling, check `/api/dataset`, and confirm local/volume persistence. Roll back by deploying the last-known-good image tags and verifying health/readiness probes. Preserve SQLite snapshots before schema or persistence changes.


## Local AI when using Docker

The native Windows/macOS launcher should normally use `OLLAMA_BASE_URL=http://127.0.0.1:11434`. Inside Docker, `127.0.0.1` refers to the container, not the host. Compose therefore defaults to `http://host.docker.internal:11434` via `OLLAMA_BASE_URL_DOCKER`. This works only if the host's Ollama service is reachable from Docker; keep it firewalled to trusted local access and do not expose port 11434 to the public Internet. If Ollama cannot be reached, local AI summaries fall back to the non-generative evidence summary. Cloud AI and shopping APIs remain optional.
