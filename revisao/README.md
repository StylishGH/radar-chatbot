# Revisão de ofertas

Um anúncio chega com título e preço. Pode ser publicado? Publicar errado é pior que deixar passar uma oferta boa, porque quem compra confia no que vê. Por isso a precisão pesa mais que o recall.

Esta é uma versão reduzida, com **dados inventados**, que mostra o método usado no Peças no Radar.

## Como funciona

```
título e preço ──> regras leem marca e código ──> modelo julga ──> código confere ──> publica ou não
```

1. **Leitura.** Cada fabricante escreve o código em um formato. As regras procuram esse formato e só devolvem um resultado quando há uma marca, uma peça e um código. Na dúvida, não devolvem nada.
2. **Modelo.** Recebe o anúncio e os dados lidos, e responde em formato fixo: publicar ou não, marca, código e motivo.
3. **Conferência.** A aprovação só vale se marca e código forem os do título, o preço for plausível e nada indicar produto usado ou outro produto.

## Resultado

32 anúncios inventados, 14 deles publicáveis, com o modelo local `qwen3.5:4b`:

| Jeito de decidir | Precisão | Recall | F1 | Publicadas por engano |
| :--- | :---: | :---: | :---: | :---: |
| Só regras | 58% | 79% | 0,67 | 8 |
| Só modelo | 86% | 86% | 0,86 | 2 |
| Modelo com os dados do título | 74% | **100%** | 0,85 | 5 |
| Modelo com os dados + conferência | **92%** | 79% | 0,85 | **1** |

- **Dar os dados prontos ao modelo tem um custo.** Ele deixou de perder ofertas boas, mas passou a aprovar outros produtos só porque a marca e o código estavam lá.
- **A conferência desfaz esse custo**, ao preço de recall: ela recusa kits com dois códigos, por exemplo.
- **No F1, o método completo não venceu o modelo sozinho.** Ele vale a pena porque aqui o erro caro é publicar a oferta errada.

### O quanto confiar nesses números

- **São poucos exemplos.** Uma única decisão diferente muda vários pontos percentuais.
- **O modelo é sensível a detalhes.** Em uma primeira rodada, com outros nomes inventados e a mesma lógica, o modelo sozinho teve F1 0,74 (precisão 77%, recall 71%) e o método completo, 0,80 (91% e 71%). A precisão do método completo quase não mudou; a do modelo sozinho, sim.
- **Quem escreveu as regras também escreveu os anúncios.** Os de teste foram escritos antes da primeira rodada, e as regras não foram ajustadas depois. Mesmo assim, não substituem anúncios reais conferidos por outra pessoa.
- **Não é o desempenho do projeto**, que usa outro modelo e outras regras.

## Limitações

- "Sensor de desgaste para pastilha" passou por tudo: tem marca, código e preço plausível, e "sensor" não está na lista de outros produtos. Uma lista de palavras nunca fica completa.
- "FT 1187", com espaço, não é reconhecido como código.
- Só o título é analisado. Foto e descrição ficam de fora.

## Como rodar

Testado com Python 3.12. Os testes não precisam de modelo.

```bash
pip install -r requirements.txt
python -m pytest -q
```

Para usar um modelo, instale o [Ollama](https://ollama.com), baixe o `qwen3.5:4b` e rode:

```bash
python -m revisor.revisar "Chave para retirar filtro de óleo Filtrevo FN210" 35
python avaliar.py --conjunto teste --saida resultados/nova.csv
```

`REVISOR_MODELO` e `OLLAMA_URL` trocam o modelo e o endereço.

| Arquivo | Conteúdo |
| :--- | :--- |
| `revisor/regras.py` | Leitura do título e impedimentos |
| `revisor/modelo.py` | Pergunta ao modelo, com resposta em formato fixo |
| `revisor/revisar.py` | Conferência da resposta |
| `avaliar.py` | Compara os quatro jeitos de decidir |
| `dados/ofertas.csv` | Anúncios inventados: 14 de ajuste e 32 de teste |
| `resultados/` | Decisão de cada jeito, anúncio por anúncio |
