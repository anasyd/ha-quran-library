import voluptuous as vol
from homeassistant import config_entries
from . import DOMAIN


class QuranFlow(config_entries.ConfigFlow, domain=DOMAIN):
    VERSION = 1

    async def async_step_user(self, user_input=None):
        if self._async_current_entries():
            return self.async_abort(reason="single_instance_allowed")
        if user_input is not None:
            return self.async_create_entry(title="Quran Library", data=user_input)
        choices = {"": "Streaming only"}
        choices.update(
            {key: str(path) for key, path in self.hass.config.media_dirs.items()}
        )
        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema(
                {
                    vol.Required(
                        "directory", default="local" if "local" in choices else ""
                    ): vol.In(choices)
                }
            ),
        )
