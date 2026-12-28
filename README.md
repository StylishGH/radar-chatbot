# Atendente do Peças no Radar

Serviço em Python que interpreta mensagens de clientes em um buscador de ofertas de autopeças. Usa [Pydantic AI](https://ai.pydantic.dev/) e valida a saída do modelo antes de ela seguir adiante.

Este repositório é um recorte do [Peças no Radar](https://pecasnoradar.com.br), projeto de três sócios. Ele traz só a camada de interpretação e conversa.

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
| `POST /conversation` | Responde conversa curta ou manda para o catálogo | `RADAR_DIALOG_MODEL` definido |
| `GET /health` | Verificação de disponibilidade | sempre |

As rotas `POST` exigem `Authorization: Bearer <token>`, com token de pelo menos 32 caracteres.

## Proteções

- **Números:** na busca, o modelo não pode omitir nem inventar dígitos, como ano ou código da peça.
- **Argumentos das ferramentas:** veículo, marca, valor e afins precisam aparecer na mensagem original.
- **Conversa:** a resposta é recusada se tiver dígitos, links, código ou certas palavras sobre preço, estoque e compatibilidade.
- **Dados de contato:** `/tools` e `/conversation` recusam e-mail, link e telefone antes de chamar o modelo.
- **Limites:** mensagem de até 500 caracteres, tempo máximo por chamada, número limitado de tentativas e descarte de resposta cortada.

## Limitações

- Os filtros são listas de palavras e expressões regulares. Outra redação pode contorná-los.
- `/interpret` não filtra dados de contato na entrada, só na saída. A mensagem chega ao provedor do modelo como foi recebida.
- Os testes usam modelos simulados. Eles verificam as regras do código, não a qualidade das respostas.
- O repositório não traz métricas de uso.
- A execução dos pedidos, o catálogo, o banco de dados e os canais de mensagem ficam no projeto privado.

## Como rodar

Testado com Python 3.12.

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
| `radar_worker/customer_tools.py` | Ferramentas tipadas e conferência dos argumentos |
| `tests/` | Testes das regras acima |
