# TinyShop

A tiny demo e-commerce backend used to exercise RepoLens.

## Overview
TinyShop has users, a shopping cart, orders and payments. Data lives in SQLite
(see `db.py`). The HTTP layer is a small Express app in `web/api.js`.

## Running
Run `python -m tinyshop` to start the worker, and `node web/api.js` for the API.

## Configuration
Settings are read from `config.yaml`: database path, session lifetime and the
payment provider's API URL.
