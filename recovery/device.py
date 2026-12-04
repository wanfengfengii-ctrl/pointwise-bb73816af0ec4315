from wire import JsonClient, Problem


class PressDevice:
    """独立背压机的 HTTP 视图。设备只认不透明令牌，不解释业务原号。"""

    def __init__(self, base):
        self.client = JsonClient(base)

    def press(self, token, mark, back):
        """落压一次。返回 (http_status, 设备结果)。断答时返回 (None, None)。"""
        try:
            return self.client.call('POST', '/presses', {'token': token, 'mark': mark, 'back': back})
        except Problem as error:
            if error.status == 503:
                return None, None
            raise

    def list_presses(self):
        return self.client.require('GET', '/presses')['presses']

    def fault(self, phase):
        return self.client.require('POST', '/fault', {'phase': phase})
