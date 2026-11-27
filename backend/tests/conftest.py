"""Shared test setup: the observation store never touches the developer's real database."""
import os
import tempfile

os.environ['WAJHAH_OBSERVATIONS_DB'] = os.path.join(tempfile.mkdtemp(prefix='wajhah-obs-'), 'observations.sqlite3')
