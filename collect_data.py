#сбор данных о травмпунктах москвы с сайта мгфомс (то же, что в тетрадке travmpunkty_parsing, только в виде функции)
import json
import re
from datetime import date
import requests
import pandas as pd
from bs4 import BeautifulSoup

page_url = "https://www.mgfoms.ru/spravochniki/travmpunkti/"
request_headers = {"User-Agent": "HSE-web-scraping-course/1.0"}
weekday_names = ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"]

#маленькие функции для очистки: лишние пробелы, html в текст, число, формат часов
def squeeze_spaces(text):
    return re.sub(r"\s+", " ", text.replace("\u200b", "")).strip() if text else None

def html_to_text(html_piece):
    return squeeze_spaces(BeautifulSoup(html_piece, "html.parser").get_text(" ", strip=True)) if html_piece else None

def to_number(text):
    return float(text) if text else None

def fix_hours(text):
    text = squeeze_spaces(text)
    match = re.fullmatch(r"(\d{1,2})\.(\d{2})-(\d{1,2})\.(\d{2})", text or "")
    if match:
        hour_from, minute_from, hour_to, minute_to = match.groups()
        return f"{int(hour_from):02d}:{minute_from}-{int(hour_to):02d}:{minute_to}"
    return text

#превращаем одну запись из справочника в одну строку будущей таблицы
def parse_point(point, collection_date):
    #если ключа с флагом у записи нет, будем считать, что флаг не стоит
    open_24h = point.get("WORK_24") == "1"

    #часы работы - на сайте они записаны по дням недели, приводим к одному виду
    #у круглосуточных пунктов сайт часы по дням не показывает, но у одного из них (id 138477) в скрытых полях остались старые часы 8.00-20.00, хотя на сайте у него написано только "Круглосуточно"
    #для всех круглосуточных пунктов (флаг WORK_24) пишем "Круглосуточно", как и показывает сайт
    hours_by_day = [fix_hours(point.get(f"DAY_{number}")) for number in range(1, 8)]
    all_days_same = len(set(hours_by_day)) == 1
    if open_24h:
        hours_text = "Круглосуточно"
    elif all_days_same:
        hours_text = hours_by_day[0]
    else:
        hours_text = "; ".join(f"{day}: {hours}" for day, hours in zip(weekday_names, hours_by_day))
    has_time_range = not open_24h and all_days_same and hours_by_day[0] is not None and "-" in hours_by_day[0]
    opens_at, closes_at = hours_by_day[0].split("-") if has_time_range else (None, None)

    #телефон - у многих вместо номера единая справочная 122, у одного есть добавочный
    phone_text = squeeze_spaces(point.get("PHONE"))
    phone_digits = re.sub(r"\D", "", re.split(r"доб", phone_text or "")[0]) or None
    if phone_digits == "122":
        phone_text = "Единая справочная 122"

    latitude, longitude = to_number(point.get("MAP_LAT")), to_number(point.get("MAP_LNG"))

    #адрес тоже чистим через html_to_text: в одном адресе на сайте остался html-код &quot;
    return {"id": int(point["ID"]),
        "name": html_to_text(point.get("TITLE")),
        "address": html_to_text(point.get("ADDRESS")),
        "lat": latitude,
        "lng": longitude,
        "population": point.get("NASELENIE"),
        "accepts_adults": point.get("ADULTS") == "1",
        "accepts_children": point.get("CHILDS") == "1",
        "works_weekends": point.get("WORK_7") == "1",
        "works_24h": open_24h,
        "hours": hours_text,
        "open_time": opens_at,
        "close_time": closes_at,
        "schedule_note": squeeze_spaces(point.get("GRAFIK")),
        "phone_text": phone_text,
        "phone_digits": phone_digits,
        "okrug_id": int(point["OKRUG"]),
        "mo_code": point.get("MO_CODE"),
        "yandex_maps_url": f"https://yandex.ru/maps/?pt={longitude},{latitude}&z=17&l=map" if latitude and longitude else None,
        "source_url": page_url,
        "collected_at": collection_date}

#качаем страницу, достаем массив allItems из скрипта и собираем таблицу
def collect_points():
    page_response = requests.get(page_url, headers=request_headers, timeout=30)
    page_response.raise_for_status()
    collection_date = date.today().isoformat()
    page_soup = BeautifulSoup(page_response.text, "html.parser")
    script_texts = [tag.string for tag in page_soup.find_all("script") if tag.string and "const allItems" in tag.string]
    data_script = script_texts[0]
    array_start = data_script.find("[", data_script.find("const allItems"))
    points, array_end = json.JSONDecoder().raw_decode(data_script[array_start:])
    return pd.DataFrame([parse_point(point, collection_date) for point in points])

#запуск из терминала: python collect_data.py
if __name__ == "__main__":
    points_table = collect_points()
    points_table.to_csv("travmpunkty_moscow.csv", index=False, encoding="utf-8-sig")
    print("сохранено травмпунктов:", len(points_table))
