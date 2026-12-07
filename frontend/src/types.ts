type Place = {cidade: string; uf: string};
export type Occurrence = {tipo: string; descricao: string; local: string | null; data_hora: string};
export type Delivery = {
  codigo_rastreio: string; nota_fiscal: string; pedido_cliente: string;
  destinatario: Place & {nome: string}; origem: Place;
  status: string; previsao_entrega: string | null; entregue_em: string | null;
  criado_em: string; atualizado_em: string; peso_kg: number;
  volumes: number; valor_frete: number; valor_mercadoria: number;
  ocorrencias: Occurrence[];
};
export type Page = {itens: DeliverySummary[]; total: number; total_paginas: number; status_disponiveis: string[]};
export type DeliverySummary = {
  codigo_rastreio: string;
  nota_fiscal: string | null;
  destinatario: {nome: string | null; cidade: string | null; uf: string | null};
  status: string | null;
  atualizado_em: string | null;
  detalhe_pendente: boolean;
};

export type DeliveryDetailResponse = Delivery | {estado: "pendente"; detalhe: Delivery | null};
