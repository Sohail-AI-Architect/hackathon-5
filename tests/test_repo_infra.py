"""Repository hygiene, packaging, Docker Compose, and Kubernetes manifest checks."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]


def _load_yaml(relative_path: str):
    return yaml.safe_load((ROOT / relative_path).read_text(encoding="utf-8"))


def test_hygiene_script_passes_on_repository():
    result = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "ci_hygiene.py")],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "Hygiene check passed" in result.stdout


def test_required_repository_meta_files_exist():
    for relative in [
        "LICENSE",
        ".gitignore",
        ".gitattributes",
        ".editorconfig",
        ".dockerignore",
        ".env.example",
        "requirements.txt",
        "requirements-dev.txt",
        "pyproject.toml",
        ".github/workflows/ci.yml",
    ]:
        assert (ROOT / relative).is_file(), f"missing {relative}"

    license_text = (ROOT / "LICENSE").read_text(encoding="utf-8")
    assert "MIT License" in license_text
    assert "Copyright (c) 2026 Sohail Nawaz" in license_text


def test_requirements_dev_inherits_runtime_dependencies():
    dev = (ROOT / "requirements-dev.txt").read_text(encoding="utf-8")
    assert "-r requirements.txt" in dev
    assert "pytest" in dev
    assert "ruff" in dev
    assert (ROOT / "production" / "requirements.txt").read_text(encoding="utf-8").strip().endswith(
        "-r ../requirements.txt"
    )


def test_dockerfiles_use_correct_entrypoints():
    api = (ROOT / "production" / "Dockerfile.api").read_text(encoding="utf-8")
    worker = (ROOT / "production" / "Dockerfile.worker").read_text(encoding="utf-8")
    dispatcher = (ROOT / "production" / "Dockerfile.dispatcher").read_text(encoding="utf-8")
    assert 'CMD ["uvicorn", "main:app"' in api
    assert 'CMD ["python", "-m", "app.agent.worker"]' in worker
    assert 'CMD ["python", "-m", "app.channels.dispatcher"]' in dispatcher
    for dockerfile in (api, worker, dispatcher):
        assert "USER appuser" in dockerfile
        assert "pip install --no-cache-dir -r requirements.txt" in dockerfile


def test_compose_defines_full_stack_without_zookeeper():
    compose = _load_yaml("docker-compose.yml")
    services = compose["services"]
    assert set(services) == {"postgres", "kafka", "api", "worker", "dispatcher"}
    assert services["postgres"]["image"] == "pgvector/pgvector:pg16"
    assert any(
        "./schema.sql:/docker-entrypoint-initdb.d/" in volume
        for volume in services["postgres"]["volumes"]
    )
    assert "zookeeper" not in services
    assert services["kafka"]["environment"]["KAFKA_PROCESS_ROLES"] == "broker,controller"

    build_expectations = {
        "api": "production/Dockerfile.api",
        "worker": "production/Dockerfile.worker",
        "dispatcher": "production/Dockerfile.dispatcher",
    }
    for service_name, dockerfile in build_expectations.items():
        service = services[service_name]
        assert service["build"]["dockerfile"] == dockerfile
        assert service["build"]["context"] == "."
        depends = service["depends_on"]
        assert depends["postgres"]["condition"] == "service_healthy"
        assert depends["kafka"]["condition"] == "service_healthy"
        env = service["environment"]
        assert "DATABASE_URL" in env
        assert "KAFKA_BOOTSTRAP_SERVERS" in env
        assert "OPENROUTER_API_KEY" in env

    api_env = services["api"]["environment"]
    assert api_env["DATABASE_URL"].startswith("postgresql+asyncpg://")
    assert api_env["KAFKA_BOOTSTRAP_SERVERS"] == "kafka:29092"
    assert "postgres" in api_env["ALLOWED_HOSTS"] or "127.0.0.1" in api_env["ALLOWED_HOSTS"]
    assert "healthcheck" in services["api"]
    assert "healthcheck" in services["postgres"]
    assert "healthcheck" in services["kafka"]


def test_kubernetes_manifests_parse_and_are_consistent():
    namespace = _load_yaml("production/k8s/namespace.yaml")
    configmap = _load_yaml("production/k8s/configmap.yaml")
    deployments = [
        _load_yaml("production/k8s/deployment-api.yaml"),
        _load_yaml("production/k8s/deployment-worker.yaml"),
        _load_yaml("production/k8s/deployment-dispatcher.yaml"),
    ]
    service = _load_yaml("production/k8s/service.yaml")
    ingress = _load_yaml("production/k8s/ingress.yaml")
    hpas = list(yaml.safe_load_all((ROOT / "production/k8s/hpa.yaml").read_text(encoding="utf-8")))
    secret = _load_yaml("production/k8s/secrets.example.yaml")

    assert namespace["metadata"]["name"] == "customer-success-fte"
    assert configmap["data"]["OPENROUTER_BASE_URL"] == "https://openrouter.ai/api/v1"
    assert "CORS_ORIGINS" in configmap["data"]
    assert "ALLOWED_HOSTS" in configmap["data"]

    deployment_names = {d["metadata"]["name"] for d in deployments}
    assert deployment_names == {
        "customer-success-api",
        "customer-success-worker",
        "customer-success-dispatcher",
    }
    for deployment in deployments:
        assert deployment["metadata"]["namespace"] == "customer-success-fte"
        container = deployment["spec"]["template"]["spec"]["containers"][0]
        env_names = {entry["name"] for entry in container["env"]}
        assert {"DATABASE_URL", "OPENROUTER_API_KEY", "KAFKA_BOOTSTRAP_SERVERS"} <= env_names
        secret_entries = [
            entry
            for entry in container["env"]
            if entry.get("valueFrom", {}).get("secretKeyRef")
        ]
        for entry in secret_entries:
            assert entry["valueFrom"]["secretKeyRef"]["name"] == "customer-success-secrets"
            assert entry["valueFrom"]["secretKeyRef"]["key"] in secret["stringData"]

    api_deployment = next(d for d in deployments if d["metadata"]["name"] == "customer-success-api")
    api_container = api_deployment["spec"]["template"]["spec"]["containers"][0]
    assert api_container["readinessProbe"]["httpGet"]["path"] == "/api/v1/ready"
    assert api_container["livenessProbe"]["httpGet"]["path"] == "/api/v1/health"
    # Probes use localhost so the configured Host allowlist accepts them.
    assert api_container["readinessProbe"]["httpGet"]["host"] == "localhost"
    assert api_container["livenessProbe"]["httpGet"]["host"] == "localhost"

    assert service["metadata"]["name"] == "customer-success-api-service"
    backend_service = ingress["spec"]["rules"][0]["http"]["paths"][0]["backend"]["service"]
    assert backend_service["name"] == service["metadata"]["name"]

    hpa_targets = {hpa["spec"]["scaleTargetRef"]["name"] for hpa in hpas}
    assert hpa_targets <= deployment_names
    assert "customer-success-api" in hpa_targets
    assert "customer-success-worker" in hpa_targets
    assert "customer-success-dispatcher" in hpa_targets

    # Example secret file contains only obvious placeholders.
    for key, value in secret["stringData"].items():
        lowered = value.lower()
        assert any(
            marker in lowered
            for marker in ("your-", "username:password", "example.com", "+14155238886")
        ), f"unexpected non-placeholder value in secrets.example.yaml for {key}"


def test_ci_workflow_runs_hygiene_tests_and_quality():
    workflow = _load_yaml(".github/workflows/ci.yml")
    assert workflow.get("on") or workflow.get(True) or workflow.get("'on'")
    jobs = workflow["jobs"]
    assert set(jobs) == {"hygiene", "tests", "quality"}
    tests_job = jobs["tests"]
    services = tests_job["services"]
    assert services["postgres"]["image"] == "pgvector/pgvector:pg16"
    step_commands = "\n".join(
        step.get("run", "") for step in tests_job["steps"] if isinstance(step, dict)
    )
    assert "scripts/apply_schema.py" in step_commands
    assert "pytest" in step_commands
    quality_commands = "\n".join(
        step.get("run", "") for step in jobs["quality"]["steps"] if isinstance(step, dict)
    )
    assert "ruff check ." in quality_commands
    assert "docker compose config" in quality_commands
    assert "verify_integration.py" in quality_commands
