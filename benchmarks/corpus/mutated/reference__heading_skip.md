# Widget API Reference

## Overview

The widget service exposes a small HTTP API for creating and listing widgets.

## Endpoints

##### GET /widgets

Returns the list of widgets as JSON.

##### POST /widgets

Creates a widget. See [error format](#error-format) for failure responses.

## Error Format

Errors return a JSON object with a message field and a numeric code.

