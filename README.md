# GFast ⚡

**Copiador Server-Side de Google Drive com Interface Gráfica**

[![Status](https://img.shields.io/badge/status-finalizado-brightgreen?style=for-the-badge)](#)
[![Plataforma](https://img.shields.io/badge/plataforma-Windows-0078D6?style=for-the-badge&logo=windows)](#)
[![Linguagem](https://img.shields.io/badge/linguagem-Python%203.10-3776AB?style=for-the-badge&logo=python)](#)
[![Backend](https://img.shields.io/badge/backend-rclone-FF6600?style=for-the-badge&logo=rclone)](#)
[![Build](https://img.shields.io/badge/build-PyInstaller%20%2B%20Docker-2496ED?style=for-the-badge&logo=docker)](#)

---

## Visão Geral

O **GFast** é uma ferramenta desktop para copiar pastas inteiras do Google Drive de forma eficiente, utilizando cópia **server-side** via [rclone](https://rclone.org/). Isso significa que os arquivos são transferidos diretamente entre os servidores do Google.

## Funcionalidades Principais

- **Cópia Server-Side (rclone):** Transferência direta entre servidores do Google via `--drive-server-side-across-configs`, sem uso de banda local.
- **Autenticação Flexível:** Suporte a token JSON (headless/automático) ou fluxo OAuth interativo via navegador.
- **Paralelismo Configurável:** Controle do número de transferências paralelas.
- **Tratamento de Limites do Google Drive:** Espera automática ao atingir o limite de 750 GB/dia; backoff automático em caso de rate limit da API.
- **Persistência de Progresso:** Estado da sessão (arquivos copiados, tempo acumulado, URLs) salvo em `progresso.json` e `config.json`.
- **Pausa e Retomada:** Interrompa e retome a cópia sem perder o histórico de arquivos já transferidos.
- **Console Integrado:** Log colorido em tempo real com níveis INFO, OK, WARN, ERROR, RCLONE, COPY e outros.
- **Contador de Tempo:** Exibição de tempo de sessão e tempo total acumulado entre sessões.

---

## Arquitetura do Sistema

```mermaid
graph TD
    A[Interface Gráfica - Tkinter] -- "Entrada do usuário" --> B[Orquestrador Python]
    B -- "Configura remotes" --> C[rclone config / rclone.conf]
    B -- "Executa subprocess" --> D[rclone copy - server-side]
    D -- "Drive API" --> E[(Google Drive Origem)]
    D -- "Drive API" --> F[(Google Drive Destino)]
    D -- "stdout JSON" --> B
    B -- "Persiste estado" --> G[progresso.json / config.json]
    B -- "Atualiza UI" --> A
```

### Tecnologias Utilizadas

| Camada                | Tecnologias                                        |
| :-------------------- | :------------------------------------------------- |
| **Interface Gráfica** | Python 3.10, Tkinter, ttk                          |
| **Orquestração**      | Python (`subprocess`, `threading`, `configparser`) |
| **Cópia de Arquivos** | rclone (`copy`, `config`, `about`, `listremotes`)  |
| **Autenticação**      | Google Drive OAuth 2.0 via rclone / Token JSON     |
| **Persistência**      | JSON (`progresso.json`, `config.json`)             |
| **Build**             | PyInstaller, Docker, Wine (`tobix/pywine:3.10`)    |

---

## Configuração e Instalação

### Pré-requisitos

| Requisito                                   | Versão   | Observação                    |
| :------------------------------------------ | :------- | :---------------------------- |
| [Python](https://www.python.org/downloads/) | 3.10+    | Para execução via script      |
| [rclone](https://rclone.org/downloads/)     | qualquer | Deve estar disponível no PATH |
| [Docker](https://www.docker.com/)           | qualquer | Apenas para build do `.exe`   |

### Opção 1 — Executar via script Python

```bash
# 1. Clone o repositório
git clone https://github.com/seu-usuario/gfast.git
cd gfast


# 2. Execute
python gfast.py
```

> **Atenção:** O `rclone` precisa estar instalado e disponível no PATH antes de executar.
> Verifique com `rclone version` no terminal.

### Opção 2 — Build do executável Windows (.exe)

```bash
# 1. Crie o diretório de saída
mkdir -p output

# 2. Build da imagem Docker
docker build -t gfast-builder .

# 3. Gere o executável — será salvo em ./output/GFast.exe
docker run --rm -v "$(pwd)/output:/output" gfast-builder
```
---
## Como Usar

### 1. Configurar as pastas

Cole os links das pastas do Google Drive nos campos **Pasta Origem** e **Pasta Destino**. Formatos aceitos:

```
https://drive.google.com/drive/folders/FOLDER_ID
https://drive.google.com/drive/u/0/folders/FOLDER_ID?usp=sharing
FOLDER_ID  (apenas o ID)
```

### 2. Iniciar a cópia

Ajuste o número de **transferências paralelas** (padrão: 10) e clique em **▶ Iniciar**. O progresso é exibido em tempo real no console integrado.

### 3. Pausar e retomar

Clique em **⏸ Pausar** a qualquer momento. O progresso é salvo automaticamente. Para retomar, clique novamente em **▶ Iniciar**.

### 4. Reiniciar

O botão **↺ Reiniciar** limpa o progresso salvo, remove as credenciais rclone e restaura o estado inicial da interface.

---

## Limites do Google Drive

| Limite                   | Comportamento                                                                              |
| :----------------------- | :--------------------------------------------------------------------------------------------------------------------- |
| **750 GB/dia de upload** | Detecta `uploadLimitExceeded`, calcula o tempo até meia-noite e aguarda automaticamente, exibindo contagem regressiva. |
| **Rate limit da API**    | Detecta `userRateLimitExceeded`, aguarda 120 segundos com backoff antes de retomar.                                    |

---

## Parâmetros do rclone
| Parâmetro                            | Valor        | Descrição                                  |
| :----------------------------------- | :----------- | :----------------------------------------- |
| `--drive-server-side-across-configs` | —            | Cópia server-side entre remotes distintos  |
| `--fast-list`                        | —            | Enumera arquivos com menos chamadas de API |
| `--checkers`                         | `32`         | Verificações paralelas de integridade      |
| `--transfers`                        | configurável | Transferências simultâneas (padrão: 10)    |
| `--drive-chunk-size`                 | `256M`       | Tamanho de chunk para uploads grandes      |
| `--tpslimit`                         | `10`         | Limite de transações por segundo           |
| `--retries`                          | `10`         | Tentativas em caso de falha                |
| `--retries-sleep`                    | `30s`        | Espera entre tentativas                    |
