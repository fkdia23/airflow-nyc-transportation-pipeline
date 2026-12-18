.DEFAULT_GOAL := help

# From https://marmelab.com/blog/2016/02/29/auto-documented-makefile.html
.PHONY: help
help:
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) | sort | awk 'BEGIN {FS = ":.*?## "}; {printf "\033[36m%-30s\033[0m %s\n", $$1, $$2}'

.PHONY: build_citibike_api
build_citibike_api: ## Build the Citi Bike API Docker image
	docker build -t airflowbook/chapter14_citibike_api services/citibike_api

.PHONY: build_citibike_db
build_citibike_db: ## Build the Citi Bike DB Docker image
	docker build -t airflowbook/chapter14_citibike_db services/citibike_db

.PHONY: build_citibike
build_citibike: build_citibike_api build_citibike_db ## Build the Citi Bike API & DB Docker images

.PHONY: build_taxi_fileserver
build_taxi_fileserver: ## Build the NYC Yellow Taxi fileserver Docker image
	docker build -t airflowbook/chapter14_taxi_fileserver services/taxi_fileserver

.PHONY: build_taxi_db
build_taxi_db: ## Build the NYC Yellow Taxi DB Docker image
	docker build -t airflowbook/chapter14_taxi_db services/taxi_db

.PHONY: build_taxi
build_taxi: build_taxi_fileserver build_taxi_db ## Build the NYC Yellow Taxi fileserver & DB Docker images

.PHONY: build_airflow
build_airflow: ## Build Airflow with additional dependencies
	docker build -t airflowbook/chapter14_airflow services/airflow

.PHONY: build_nyc_transportation_api
build_nyc_transportation_api: ## Build NYC Transportation API
	docker build -t airflowbook/chapter14_nyc_transportation_api services/nyc_transportation_api

.PHONY: build_all
build_all: build_citibike build_taxi build_airflow build_nyc_transportation_api ## Build all Docker images (warning: takes long!)

# ======================== Demo: collect rides, export them and build the published page ========================

MINUTES ?= 60

.PHONY: demo_up
demo_up: ## Build and start the twelve services (first start: about 15 minutes of imports)
	docker compose up -d --build

.PHONY: demo_wait
demo_wait: ## Wait until the taxi and Citi Bike databases are imported
	bash scripts/wait_for_sources.sh

.PHONY: demo_collect
demo_collect: ## Let the DAG collect rides for MINUTES minutes (default 60) and show progress
	bash scripts/collect.sh $(MINUTES)

.PHONY: demo_export
demo_export: ## Export the collected rides to results/<run>.json
	python3 scripts/export_results.py

.PHONY: demo_trigger
demo_trigger: ## Run the DAG now instead of waiting for the next quarter hour (local tests only)
	docker compose exec -T taxi_fileserver sh -c "exec /etc/periodic/15min/get_last_hour"
	docker compose exec -T scheduler airflow dags trigger nyc_dag

.PHONY: site
site: ## Build the published page in _site/ from site/ and results/
	python3 scripts/build_site.py

.PHONY: site_preview
site_preview: site ## Build the published page and serve it on http://localhost:8000
	python3 -m http.server --directory _site 8000
