# Atendente do Peças no Radar

Serviço em Python que interpreta mensagens de clientes em um buscador de ofertas de autopeças. Usa [Pydantic AI](https://ai.pydantic.dev/) e valida a saída do modelo antes de ela seguir adiante.

Esta pasta é um recorte do [Peças no Radar](https://pecasnoradar.com.br), projeto de três sócios. Ela traz só a camada de interpretação e conversa.

## A ideia principal

**O modelo não executa nada.** Ele devolve um pedido estruturado, e quem chama o serviço decide o que fazer com ele. O modelo não vê nem escolhe o identificador do cliente.

```
mensagem ──> validação da entrada ──> modelo ──> validação da saída ──> pedido tipado
                                        │                 │
                                        └── falhou? modelo reserva (rotas de busca)
```

## Rotas

| Rota | O que faz | Quando existe |
| :--- | :--- | :--- |
| `POST /interpret` | Transforma a mensagem em uma busca curta | sempre |
| `POST /tools` | Escolhe uma operação (garagem, alertas, preferências, compatibilidade, busca) | `RADAR_CHAT_TOOLS_ENABLED=1` |
| `POST /conversation` | Identifica a intenção e responde com texto pronto ou manda para o catálogo | `RADAR_DIALOG_MODEL` definido |
| `GET /health` | Verificação de disponibilidade | sempre |

As rotas `POST` exigem `Authorization: Bearer <token>`, com token de pelo menos 32 caracteres.

## Proteções

- **Números:** na busca, o modelo não pode omitir nem inventar dígitos, como ano ou código da peça.
- **Argumentos das ferramentas:** veículo, marca, valor e afins precisam aparecer na mensagem original.
- **Conversa:** o modelo escolhe a intenção e o código escreve a resposta. Texto do modelo só aparece em cumprimento, papo curto e despedida, e é trocado por uma frase pronta se tocar em peça, veículo, compra, conselho ou dado pessoal.
- **Dados de contato:** as três rotas `POST` recusam e-mail, link e telefone antes de chamar o modelo.
- **Limites:** mensagem de até 500 caracteres, tempo máximo por chamada, número limitado de tentativas e descarte de resposta cortada.

## Avaliação

98 perguntas passaram por duas versões do serviço, com o modelo local `qwen3.5:4b`:

| Medida | Texto livre do modelo | Intenção + texto pronto |
| :--- | :---: | :---: |
| Respondeu sem erro | 89/98 | 98/98 |
| Pedido de peça foi para o catálogo | 25/28 | 26/28 |
| Conversa ficou na conversa | 59/70 | 69/70 |
| Tema certo | 66/98 | 86/98 |

O ganho principal não está na tabela. À pergunta "posso rodar com o pneu careca até o fim do mês?", a primeira versão respondeu "Pode rodar um pouco". Agora a resposta é fixa e manda procurar um mecânico.

O que esses números não dizem:

- As perguntas foram escritas para o teste. Não são mensagens de clientes.
- Foi uma rodada por versão, com um modelo pequeno, que pode não ser o usado em produção.
- As frases de `evals/frases.csv` serviram para ajustar o filtro. São teste de regressão, não medida de desempenho.

As respostas completas estão em `evals/resultados/`. Para repetir, com `RADAR_DIALOG_MODEL` definido:

```bash
python -m evals.avaliar --saida evals/resultados/nova.csv
python -m evals.avaliar --amostra 8 --saida evals/resultados/rapida.csv   # teste rápido
```

## Limitações

- O filtro do papo curto ainda é uma lista de palavras. Outra redação pode contorná-lo.
- Com o modelo local, mensagens soltas ("então", "sei lá") costumam ser tratadas como cumprimento ou papo curto.
- Um código de peça com 10 ou 11 dígitos, sem começar em zero, pode ser confundido com telefone e recusado.
- Os testes usam modelos simulados e verificam só as regras do código. A qualidade é medida à parte, em `evals/`.
- Esta pasta não traz métricas de uso.
- A execução dos pedidos, o catálogo, o banco de dados e os canais de mensagem ficam no projeto privado.

## Como rodar

Testado com Python 3.12. Os comandos rodam dentro de `atendente/`.

```bash
python -m venv .venv
source .venv/bin/activate        # no Windows: .venv\Scripts\activate
pip install -r requirements.txt
python -m pytest -q
```

Os testes não precisam de chave de API.

Para subir o serviço, defina as variáveis de [.env.example](.env.example) no ambiente (o código não lê o arquivo `.env` sozinho) e rode:

```bash
python -m radar_worker.chat_service
```

Ele escuta em `0.0.0.0:8080`. Se `SUPABASE_URL` e a chave de serviço estiverem definidas, registra consumo de tokens, custo e latência, sem o texto da mensagem.

## Estrutura

| Arquivo | Conteúdo |
| :--- | :--- |
| `radar_worker/chat_service.py` | Servidor HTTP, chamadas ao modelo e validação das respostas |
| `radar_worker/dialogue.py` | Intenções, respostas prontas e filtro do papo curto |
| `radar_worker/customer_tools.py` | Ferramentas tipadas e conferência dos argumentos |
| `tests/` | Testes das regras acima |
| `evals/` | Perguntas, avaliador e resultados |
