#приложение "ближайший травмпункт в москве": адрес -> координаты -> фильтр и расстояние по нашей таблице -> пояснение от qwen
import math
import os
import re
import pandas as pd
import requests
import streamlit as st
import collect_data

#настройки: файл с таблицей, локальная модель qwen, сколько травмпунктов показываем, границы москвы и области
data_path = "travmpunkty_moscow.csv"
qwen_model_name = "qwen3:4b-instruct"
ollama_url = "http://localhost:11434/api/chat"
results_count = 3
moscow_bounds = {"lat_from": 55.1, "lat_to": 56.1, "lng_from": 36.7, "lng_to": 38.1}

#ключ геокодера берем из переменных окружения или из файла .streamlit/secrets.toml
def get_secret(name):
    value = os.environ.get(name)
    if value:
        return value
    try:
        return st.secrets[name]
    except Exception:
        return None

#читаем таблицу травмпунктов, st.cache_data не дает читать файл заново при каждом клике
@st.cache_data
def load_points():
    return pd.read_csv(data_path, dtype={"mo_code": str, "phone_digits": str})

#расстояние между двумя точками по прямой в километрах (формула гаверсинусов)
def distance_km(lat_from, lng_from, lat_to, lng_to):
    earth_radius = 6371
    d_lat = math.radians(lat_to - lat_from)
    d_lng = math.radians(lng_to - lng_from)
    a = math.sin(d_lat / 2) ** 2 + math.cos(math.radians(lat_from)) * math.cos(math.radians(lat_to)) * math.sin(d_lng / 2) ** 2
    return 2 * earth_radius * math.asin(math.sqrt(a))

#яндекс геокодер: превращает адрес, улицу или метро в координаты
def find_coordinates(address_text, api_key):
    query = address_text if "москв" in address_text.lower() else f"Москва, {address_text}"
    bbox = f"{moscow_bounds['lng_from']},{moscow_bounds['lat_from']}~{moscow_bounds['lng_to']},{moscow_bounds['lat_to']}"
    response = requests.get("https://geocode-maps.yandex.ru/1.x/", params={"apikey": api_key, "geocode": query, "format": "json", "lang": "ru_RU", "results": 1, "bbox": bbox, "rspn": 1}, timeout=20)
    response.raise_for_status()
    found = response.json()["response"]["GeoObjectCollection"]["featureMember"]
    if not found:
        return None
    geo_object = found[0]["GeoObject"]
    lng, lat = [float(number) for number in geo_object["Point"]["pos"].split()]
    return {"lat": lat, "lng": lng, "address": geo_object["metaDataProperty"]["GeocoderMetaData"]["text"]}

#один вызов локальной модели qwen: передаем ей только отобранные записи из нашей таблицы
def ask_qwen(prompt):
    response = requests.post(ollama_url, json={
        "model": qwen_model_name,
        "messages": [{"role": "user", "content": prompt}],
        "stream": False,
        "options": {"temperature": 0.1, "num_predict": 80}
    }, timeout=180)
    response.raise_for_status()
    answer = response.json()["message"]["content"].strip()
    if not answer:
        raise ValueError("модель вернула пустой ответ")
    return answer

#ии-функция: просим qwen одним предложением объяснить, почему выбран этот травмпункт
def explain_choice(best_point, who, only_24h):
    population = "принимает детей" if who == "Ребенок" else "принимает взрослых"
    hours = "работает круглосуточно" if bool(best_point["works_24h"]) else f"часы работы: {best_point['hours']}"
    prompt = (
        "Ты помощник справочной по травмпунктам Москвы. Напиши ровно одно короткое предложение на русском языке, "
        "не более 20 слов. Объясни, почему выбранный вариант подходит человеку. "
        "Укажи расстояние по прямой и соответствие условиям. "
        "Не повторяй название учреждения, адрес и телефон: они уже показаны в карточке. "
        "Не перечисляй другие варианты, не добавляй медицинских советов и не придумывай факты. "
        f"Условия: помощь нужна — {who.lower()}; только круглосуточные — {'да' if only_24h else 'нет'}. "
        f"Данные первого варианта: расстояние — {best_point['distance_km']:.1f} км; {population}; {hours}."
    )
    return ask_qwen(prompt)

#карточка одного травмпункта
def show_point(place_number, point):
    if point["works_24h"]:
        hours_text = "круглосуточно, без выходных"
    elif point["works_weekends"]:
        hours_text = f"без выходных, {point['hours']}"
    else:
        hours_text = point["hours"]
    with st.container(border=True):
        st.markdown(f"**{place_number}. {point['name']}**")
        st.write(f"Адрес: {point['address']}")
        st.write(f"Расстояние по прямой: {point['distance_km']:.1f} км")
        st.write(f"Принимает: {point['population'].lower()}")
        st.write(f"Часы работы: {hours_text}")
        st.write(f"Телефон: {point['phone_text']}")
        if isinstance(point["yandex_maps_url"], str):
            st.link_button("Открыть на Яндекс.Картах", point["yandex_maps_url"])

#главная функция поиска: проверяем ввод, ищем координаты, фильтруем таблицу и показываем ближайшие пункты
def run_search(points_table, address_text, who, only_24h):
    if len(address_text) < 3:
        st.warning("Введите адрес, улицу или станцию метро (хотя бы 3 символа).")
        return
    geocoder_key = get_secret("YANDEX_GEOCODER_KEY")
    if not geocoder_key:
        st.error("Не задан ключ геокодера YANDEX_GEOCODER_KEY. Введите его в тетрадке запуска.")
        return
    try:
        place = find_coordinates(address_text, geocoder_key)
    except Exception as error:
        st.error("Не получилось определить адрес. Проверьте ключ геокодера и подключение к интернету.")
        st.caption(f"Техническая причина: {type(error).__name__}: {str(error)[:200]}")
        return
    inside_moscow = place is not None and moscow_bounds["lat_from"] <= place["lat"] <= moscow_bounds["lat_to"] and moscow_bounds["lng_from"] <= place["lng"] <= moscow_bounds["lng_to"]
    if not inside_moscow:
        st.warning("Не нашли такой адрес в Москве. Попробуйте уточнить: улица и дом или станция метро.")
        return

    #фильтры: кого принимает и круглосуточно ли
    suitable = points_table[points_table["accepts_children" if who == "Ребенок" else "accepts_adults"]]
    if only_24h:
        suitable = suitable[suitable["works_24h"]]
    if suitable.empty:
        st.warning("Под выбранные условия в справочнике нет ни одного травмпункта.")
        return

    #расстояние от пользователя до каждого подходящего травмпункта, берем ближайшие
    suitable = suitable.copy()
    suitable["distance_km"] = suitable.apply(lambda row: distance_km(place["lat"], place["lng"], row["lat"], row["lng"]), axis=1)
    nearest = suitable.sort_values("distance_km").head(results_count)

    st.success(f"Адрес определен как: {place['address']}")
    st.subheader("Ближайшие травмпункты")
    for place_number, (_, point) in enumerate(nearest.iterrows(), start=1):
        show_point(place_number, point)
    st.map(nearest[["lat", "lng"]].rename(columns={"lng": "lon"}))

    #короткое пояснение ии не влияет на поиск: если qwen недоступна, карточки травмпунктов все равно остаются
    try:
        with st.spinner("Qwen готовит короткое пояснение..."):
            answer = explain_choice(nearest.iloc[0], who, only_24h)
        st.markdown("**Пояснение ИИ (Qwen3 4B Instruct)**")
        st.write(answer)
    except Exception as error:
        st.info("Локальная модель ИИ сейчас недоступна. Результаты поиска взяты прямо из справочника.")
        st.caption(f"Техническая причина: {type(error).__name__}: {str(error)[:200]}")

    st.info("В экстренной ситуации, при угрозе жизни или резком ухудшении состояния, звоните 112 или 103. Перед поездкой уточните по телефону, что травмпункт принимает пациентов сейчас.")
    st.caption("Расстояние считается по прямой, а не по дороге. Часы работы и телефоны взяты из справочника МГФОМС и могут отличаться от реальных.")

#страница
st.set_page_config(page_title="Травмпункты Москвы", page_icon="🩹")
if not os.path.exists(data_path):
    st.error(f"Не найден файл {data_path}. Сначала запустите collect_data.py или положите рядом сохраненный CSV.")
    st.stop()
points_table = load_points()

#боковая панель: сведения о данных и кнопка обновления справочника
with st.sidebar:
    st.header("Данные")
    st.write(f"Травмпунктов в таблице: {len(points_table)}")
    st.write(f"Дата сбора: {points_table['collected_at'].iloc[0]}")
    st.caption("Источник: справочник МГФОМС, mgfoms.ru/spravochniki/travmpunkti")
    if "update_message" in st.session_state:
        st.info(st.session_state.pop("update_message"))
    if st.button("Обновить данные с сайта"):
        try:
            with st.spinner("Загружаем справочник..."):
                new_table = collect_data.collect_points()
                if new_table.empty:
                    raise ValueError("справочник пришел пустым")
                new_table.to_csv(data_path, index=False, encoding="utf-8-sig")
            st.cache_data.clear()
            st.session_state["update_message"] = f"Данные обновлены, травмпунктов: {len(new_table)}"
        except Exception as error:
            st.session_state["update_message"] = f"Не получилось обновить данные, остались прежние. Причина: {type(error).__name__}"
        st.rerun()

st.title("Ближайший травмпункт в Москве")
st.warning("При угрозе жизни звоните 103 или 112. Приложение учебное, данные справочника могут быть неточными.")

st.text_input("Где вы находитесь? Адрес, улица или станция метро", key="address_text", placeholder="например: метро Сокол или Ленинский проспект, 10")
st.radio("Кому нужна помощь?", ["Взрослый", "Ребенок"], key="who", horizontal=True)
st.checkbox("Только круглосуточные", key="only_24h")
if st.button("Найти травмпункт", type="primary"):
    run_search(points_table, st.session_state["address_text"].strip(), st.session_state["who"], st.session_state["only_24h"])
