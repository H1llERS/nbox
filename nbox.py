import io
import filetype
import requests
from typing import Optional


class NBOX:
    """
    Простой загрузчик для https://ninjabox.org/put
    Пример:
        loader = NBOX()
        loader.add_photo(bytes_array)
        loader.add_photo(bytes_array1, filename="a.jpg")
        url = loader.load()             # sync
        # или
        url = await loader.load_async() # async (требует aiohttp)
    """

    def __init__(self, url: str = "https://ninjabox.org/put",
                 protect: str = "off", delete: str = "off",
                 password: str = "", quantity: str = ""):
        self.url = url
        self.form = {
            "protect": protect,
            "delete": delete,
            "password": password,
            "quantity": quantity
        }
        self._photos = []  # list of tuples (bytes_io, filename, content_type)

    def add_photo(self, data: bytes, filename: Optional[str] = None, content_type: Optional[str] = None):
        """
        Добавляет изображение в виде bytes.
        Если filename не указан, будет сгенерировано имя image_{n}.ext по типу изображения.
        content_type определяется автоматически если не передан.
        """
        if not isinstance(data, (bytes, bytearray)):
            raise TypeError("data must be bytes or bytearray")

        kind = filetype.guess(data)
        ext = None
        if kind:
            ext = kind.extension
        if filename is None:
            filename = f"image_{len(self._photos)+1}.{ext or 'bin'}"

        if content_type is None:
            if kind:
                content_type = kind.mime
            else:
                content_type = "application/octet-stream"

        bio = io.BytesIO(data)
        bio.name = filename  # requests/aiohttp могут использовать attribute .name
        bio.seek(0)
        self._photos.append((bio, filename, content_type))

    def load(self, timeout: int = 30) -> str:
        """
        Синхронная отправка. Возвращает итоговый URL (Location header или финальный URL ответа).
        """
        if not self._photos:
            raise RuntimeError("No photos added. Use add_photo() first.")

        files = []
        # requests allows list of tuples with same field name
        for bio, filename, content_type in self._photos:
            bio.seek(0)
            files.append(("files", (filename, bio, content_type)))

        try:
            resp = requests.post(self.url, files=files, data=self.form, allow_redirects=True, timeout=timeout)
            resp.raise_for_status()
            result_url = resp.headers.get("Location") or resp.url
            return result_url
        finally:
            # закрыть все BytesIO
            for bio, _, _ in self._photos:
                try:
                    bio.close()
                except Exception:
                    pass
            self._photos.clear()

    async def load_async(self, timeout: int = 30) -> str:
        """
        Асинхронная отправка. Требует aiohttp.
        Возвращает итоговый URL аналогично load().
        """
        try:
            import aiohttp
        except ImportError as e:
            raise RuntimeError("aiohttp is required for load_async(). Install with: pip install aiohttp") from e

        if not self._photos:
            raise RuntimeError("No photos added. Use add_photo() first.")

        data = aiohttp.FormData()
        for k, v in self.form.items():
            data.add_field(k, v)

        for bio, filename, content_type in self._photos:
            bio.seek(0)
            # read bytes for aiohttp (FormData will accept bytes)
            content = bio.read()
            data.add_field("files", content, filename=filename, content_type=content_type)

        try:
            timeout_obj = aiohttp.ClientTimeout(total=timeout)
            async with aiohttp.ClientSession(timeout=timeout_obj) as session:
                async with session.post(self.url, data=data, allow_redirects=True) as resp:
                    resp.raise_for_status()
                    # aiohttp returns yarl.URL; cast to str
                    result_url = resp.headers.get("Location") or str(resp.url)
                    return result_url
        finally:
            for bio, _, _ in self._photos:
                try:
                    bio.close()
                except Exception:
                    pass
            self._photos.clear()


if __name__ == "__main__":
    # Пример использования
    loader = NBOX(protect="off", delete="off", password="", quantity="")
    with open("1.png", "rb") as f:
        data1 = f.read()
    with open("2.png", "rb") as f:
        data2 = f.read()
    loader.add_photo(data1)
    loader.add_photo(data2)
    url = loader.load()
    print("Uploaded URL:", url)
