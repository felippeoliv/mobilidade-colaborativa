# Traçados do VLT reconstruídos pelo GPS

O GTFS publicado pela SMTR não traz o VLT, e os registros de GPS do VLT vêm sem traçado. Os arquivos desta pasta reconstroem o traçado de cada linha e sentido a partir das posições.

## Arquivos

| Arquivo | Conteúdo |
| --- | --- |
| `gps-vlt.csv` | Registros de GPS do VLT extraídos dos três sábados do histórico e dos dois sábados do caso principal. Gerado por `scripts/vlt_extrair.py`. |
| `shapes-vlt.txt` | Os 8 traçados no formato do `shapes.txt` do GTFS, com um ponto a cada 5 m. |
| `tracados-vlt.geojson` | Os mesmos traçados em GeoJSON, com as medidas de ajuste nas propriedades. |
| `malha-vlt-pixels.csv` | A malha de trilhos inteira detectada, para conferência. |
| `resumo.csv` | Comprimento e ajuste de cada traçado, com todos os dados. |
| `validacao-sabado-b.csv` | Ajuste medido num sábado que ficou fora da construção. |

O mapa interativo fica em `analise/mapa-vlt.html`.

## Como refazer

```bash
python3 scripts/vlt_extrair.py dados/vlt/gps-vlt.csv <arquivos de GPS .jsonl.xz ou .jsonl.gz>
python3 scripts/vlt_tracado.py dados/vlt/gps-vlt.csv dados/vlt
python3 scripts/vlt_tracado.py dados/vlt/gps-vlt.csv /tmp/validacao --validar gps-sabado-b.jsonl.xz
```

O método está descrito no topo de `scripts/vlt_tracado.py`. Depende só de numpy, pandas e scipy.

## O que os dados do VLT têm de difícil

- **O mesmo código é usado por vários bondes ao mesmo tempo.** A mediana é de 3 bondes por código. O script separa os bondes pela continuidade da posição.
- **Há registros com a linha trocada.** Aparecem pontos de uma linha em trechos que ela não percorre. O script usa só trechos com passagem forte da linha.
- **Bonde parado manda posição a cada segundo.** Terminais e pátio dominariam a contagem, então a construção e as medidas usam só pontos em movimento, acima de 2 m/s.
- **Ida e volta nem sempre usam a mesma rua.** Por isso cada sentido tem o próprio traçado. Na Linha 2, que tem poucos pontos, os dois sentidos usam o traçado da linha inteira, invertido.

## Limites

- Os nomes das linhas e o rótulo de ida ou volta vêm do GPS e não foram conferidos com a operadora.
- Não há pontos de parada. As estações ainda precisam ser inferidas, por exemplo pelos lugares onde os bondes param com frequência.
- A distância mediana dos pontos em movimento ao traçado fica entre 11 e 19 m no sábado reservado. Parte disso é ruído de GPS e parte são registros com a linha trocada.
