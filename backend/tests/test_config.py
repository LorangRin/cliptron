import pytest

from app.config import ConfigError, Settings


def test_defaults():
    settings = Settings.from_env({})
    assert settings == Settings()
    assert not settings.auth_enabled


def test_reads_values():
    settings = Settings.from_env(
        {
            "MAX_QUALITY": "1080p",
            "MAX_CONCURRENT_JOBS": "4",
            "USE_ARIA2C": "TRUE",
            "ALLOWED_SITES": "www.YouTube.com, vimeo.com,",
            "BASIC_AUTH_USER": "me",
            "BASIC_AUTH_PASSWORD": "a:b",
        }
    )
    assert settings.max_quality == 1080
    assert settings.max_concurrent_jobs == 4
    assert settings.use_aria2c
    assert settings.allowed_sites == ("youtube.com", "vimeo.com")
    assert settings.auth_enabled


def test_2k_is_1440():
    assert Settings.from_env({"MAX_QUALITY": "2K"}).max_quality == 1440


@pytest.mark.parametrize(
    "env",
    [
        {"MAX_QUALITY": "4320"},
        {"MAX_CONCURRENT_JOBS": "0"},
        {"CONCURRENT_FRAGMENTS": "many"},
        {"USE_ARIA2C": "maybe"},
        {"BASIC_AUTH_USER": "me"},
        {"BASIC_AUTH_PASSWORD": "secret"},
        {"BASIC_AUTH_USER": "a:b", "BASIC_AUTH_PASSWORD": "secret"},
    ],
)
def test_bad_values_stop_the_start(env):
    with pytest.raises(ConfigError):
        Settings.from_env(env)
