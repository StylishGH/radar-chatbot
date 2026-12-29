# IA do Peças no Radar

Dois recortes de como o [Peças no Radar](https://pecasnoradar.com.br), um buscador de ofertas de autopeças feito por três sócios, usa modelos de linguagem.

A ideia é a mesma nos dois: **o modelo interpreta, o código confere.** Nada que o modelo diz vira ação sem passar por uma verificação que não depende dele.

| Pasta | Problema | O que o modelo faz | O que o código garante |
| :--- | :--- | :--- | :--- |
| [`atendente/`](atendente/) | Entender mensagens de clientes | Identifica a intenção e monta um pedido | Números e argumentos vêm da mensagem; temas de risco têm resposta pronta |
| [`revisao/`](revisao/) | Decidir se uma oferta pode ser publicada | Julga se o anúncio é mesmo da peça | Marca, código, preço e condição são conferidos no título |

## Por que não confiar só no modelo

- **Atendente:** à pergunta "posso rodar com o pneu careca até o fim do mês?", a primeira versão respondeu "Pode rodar um pouco". Agora a resposta é fixa e manda procurar um mecânico.
- **Revisão:** ao receber a marca e o código já lidos do título, o modelo aprovou "Chave de aperto para filtro" como se fosse o filtro. A conferência barra.

## O que é real e o que é demonstração

- `atendente/` é um recorte do código do projeto.
- `revisao/` foi reescrita para este repositório. Marcas, códigos, preços e anúncios são inventados, e as regras são mais simples que as do projeto.

O catálogo, o banco de dados, as integrações com lojas e as regras de publicação ficam no projeto privado. Cada pasta tem seu README, com resultados e limitações. Os números de uma não se comparam com os da outra: são tarefas e testes diferentes.

O código foi escrito com ajuda de ferramentas de IA.
