#!/bin/bash
set -e

RELEASE=webapp
NAMESPACE=bom6cs
CHART=./helm/webapp

if ! command -v helm >/dev/null 2>&1; then
    echo "Helm is not installed."
    exit 1
fi

if helm status "$RELEASE" -n "$NAMESPACE" >/dev/null 2>&1; then
    echo "Upgrading release $RELEASE..."
    helm upgrade "$RELEASE" "$CHART" --namespace "$NAMESPACE"
else
    echo "Installing release $RELEASE..."
    helm install "$RELEASE" "$CHART" --namespace "$NAMESPACE" --create-namespace
fi

helm status "$RELEASE" --namespace "$NAMESPACE"
