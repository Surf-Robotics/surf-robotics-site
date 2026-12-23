"""Storage access used by the existing presentation helpers."""
from flask import request
from . import store


def _load_posts(): return store.records('posts')
def _save_posts(values): store.save_records('posts', values)
def _load_robots(): return store.records('robots')
def _save_robots(values): store.save_records('robots', values)
def _load_home_data(): return store.page('home')
def _save_home_data(value): store.save_page('home', value, request.form.get('intent') == 'draft')
def _load_about_data(): return store.page('about')
def _save_about_data(value): store.save_page('about', value, request.form.get('intent') == 'draft')
def _load_season_data(): return store.season()
def _save_season_data(value): store.save_season(value, draft=request.form.get('intent') == 'draft')
def _load_member_accounts(): return store.accounts()
def _load_outreach_responses(): return store.records('outreach_responses')
