#!/usr/bin/env python3
import json

with open('.claude/runners/results/wave4-debug-20260115-223724.json', 'r') as f:
    data = json.load(f)

for result in data['results']:
    article = result['article']
    print(f'\n{"="*80}')
    print(f'АРТИКУЛ: {article}')
    print(f'{"="*80}')
    
    # Собираем все валидные цены
    prices = []
    for url_data in result.get('urls', []):
        if 'validation' in url_data and 'price' in url_data['validation']:
            price_data = url_data['validation']['price']
            if price_data.get('is_valid'):
                prices.append({
                    'price_usd': price_data.get('price_usd'),
                    'price_original': price_data.get('price_original'),
                    'currency': price_data.get('currency'),
                    'brand': price_data.get('brand'),
                    'url': url_data.get('url', '')
                })
    
    # Собираем все веса
    weights = []
    # Из snippet_weights
    for sw in result.get('snippet_weights', []):
        weights.append({
            'value_kg': sw.get('value_kg'),
            'value': sw.get('value'),
            'unit': sw.get('unit'),
            'source': 'snippet',
            'url': sw.get('url', '')
        })
    # Из validation.weight
    for url_data in result.get('urls', []):
        if 'validation' in url_data and 'weight' in url_data['validation']:
            weight_data = url_data['validation']['weight']
            if weight_data.get('is_valid'):
                weights.append({
                    'value_kg': weight_data.get('weight_kg'),
                    'value': weight_data.get('weight'),
                    'unit': weight_data.get('weight_unit'),
                    'source': 'scrapfly',
                    'url': url_data.get('url', '')
                })
    
    # Выводим цены
    print(f'\n💰 НАЙДЕННЫЕ ЦЕНЫ ({len(prices)}):')
    if prices:
        prices_sorted = sorted(prices, key=lambda x: x['price_usd'] if x['price_usd'] else float('inf'))
        for i, p in enumerate(prices_sorted, 1):
            print(f'  {i}. ${p["price_usd"]:.2f} USD ({p["price_original"]} {p["currency"]}) - {p["brand"]}')
            print(f'     {p["url"][:80]}...')
    else:
        print('  ❌ Цены не найдены')
    
    # Выводим веса
    print(f'\n⚖️  НАЙДЕННЫЕ ВЕСА ({len(weights)}):')
    if weights:
        weights_sorted = sorted(weights, key=lambda x: x['value_kg'] if x['value_kg'] else float('inf'))
        for i, w in enumerate(weights_sorted, 1):
            print(f'  {i}. {w["value_kg"]} kg ({w["value"]} {w["unit"]}) - источник: {w["source"]}')
            print(f'     {w["url"][:80]}...')
    else:
        print('  ❌ Веса не найдены')
