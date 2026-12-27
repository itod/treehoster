from urllib.parse import quote, unquote


class IdConverter:
    regex = r'\d+'
    
    def to_python(self, value):
        return int(value)
    
    def to_url(self, value):
        return str(value)


class YearConverter:
    regex = r'\d{4}'
    
    def to_python(self, value):
        return int(value)
    
    def to_url(self, value):
        return str(value)


class GenderConverter:
    regex = r'male|female'
    
    def to_python(self, value):
        return value
    
    def to_url(self, value):
        return value


class LocationConverter:
    regex = r'.*'
    
    def to_python(self, value):
        return unquote(value) if value and len(value) else ''
    
    def to_url(self, value):
        return quote(value) if value and len(value) else ''