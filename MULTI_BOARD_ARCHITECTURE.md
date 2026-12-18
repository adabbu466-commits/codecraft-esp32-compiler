# CodeCraft Multi-Board Architecture

`config/boards.json` is the single source of truth for board identifiers,
display names, Arduino CLI platform IDs, FQBNs and package index URLs.

## Registered targets
- Arduino AVR: Uno, classic Nano, Mega 2560, Leonardo, Micro
- ESP: ESP32 DevKit V1, ESP32-S3, ESP32-C3, ESP32-C6, ESP8266 NodeMCU, Wemos D1 Mini
- Raspberry Pi Pico: Pico and Pico W using the Earle Philhower Arduino-Pico core
- STM32: Blue Pill F103C8 and Nucleo F401RE using STM32duino

## Adding a board
Add a unique object to `config/boards.json` with `id`, `name`, `family`,
`platform`, `fqbn`, and `package_index`. The workflow looks up the ID in
the registry and does not accept arbitrary FQBN values from callers.

## Integration boundary
This repository is the compiler backend only. The Cloudflare Worker and
Android application are separate components. The current gateway is still
ESP32-specific until its validation, workflow dispatch, status polling and
artifact retrieval are changed to use `board_id` and the generic workflow.
The Android board picker, USB upload protocols and serial monitor also need
separate app-side integration.

## Support boundary
A registry entry defines a compilation target; it does not prove that every
board revision, bootloader, programmer, upload transport or USB OTG flow works.
Nano bootloader options, STM32 upload methods and Pico UF2 deployment require
board-specific settings and physical-device testing. This workflow compiles
firmware only; it does not flash a connected board.
