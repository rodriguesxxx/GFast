FROM docker.io/tobix/pywine:3.10

ARG SCRIPT_NAME=gfast.py

WORKDIR /build

RUN wine pip install pyinstaller --quiet

COPY src/${SCRIPT_NAME} .

RUN rm -rf dist build *.spec

RUN wine pyinstaller \
        --clean \
        --onefile \
        --noconsole \
        --windowed \
        --name GFast \
        ${SCRIPT_NAME}

CMD ["sh", "-c", "cp dist/GFast.exe /output/GFast.exe && echo 'GFast.exe copiado para /output'"]