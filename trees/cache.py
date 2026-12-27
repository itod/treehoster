import logging, pprint

from django.core.cache import caches
from django.conf import settings


_CACHE_TAB = {}

class _ModelCache(object):
    """Exists for decorating/logging cache fetches"""
    @classmethod
    def _instance(cls, label):
        """NOT THREAD SAFE"""
        obj = _CACHE_TAB.get(label, None)
        if not obj:
            obj = cls(label)
            _CACHE_TAB[label] = obj
        return obj
    
    def __init__(self, label):
        super().__init__()
        self._logger = logging.getLogger(self.__class__.__name__)
        self._pp = pprint.PrettyPrinter(indent=2)
        self._label = label
        self._cache = caches[label]
    
    def log(self, method, key, value):
        try:
            msg = '\nCACHE[label:{label}, backend:{backend}] {method}\nKEY(s):{key},\nVALUE(s):{value}\n'.format(
                label=self._label,
                backend=self._cache.__class__.__name__,
                method=method,
                key=self._pp.pformat(key),
                value=self._pp.pformat(value),
            )
            self._logger.debug(msg)
        except Exception as ex:
            print(ex) # TODO SEASON
            pass
    
    def get(self, key):
        value = self._cache.get(key)
        self.log('get', key, value)
        return value
    
    def get_many(self, keys):
        value = self._cache.get_many(keys)
        self.log('get_many', keys, value)
        return value
    
    def set(self, key, value):
        # assert not isinstance(value, QuerySet)
        self.log('set', key, value)
        self._cache.set(key, value)


class DefaultCache(_ModelCache):
    @classmethod
    def instance(cls, dummy=False):
        label = settings.DEFAULT_CACHE_LABEL
        if dummy or not settings.ENABLE_DEFAULT_CACHE:
            label = settings.DUMMY_CACHE_LABEL
        obj = cls._instance(label)
        return obj


class DomainEnumCache(_ModelCache):
    @classmethod
    def instance(cls, dummy=False):
        label = settings.DOMAIN_ENUM_CACHE_LABEL
        if dummy or not settings.ENABLE_DOMAIN_ENUM_CACHE:
            label = settings.DUMMY_CACHE_LABEL
        obj = cls._instance(label)
        return obj


class EntityCache(_ModelCache):
    @classmethod
    def instance(cls, dummy=False):
        label = settings.ENTITY_CACHE_LABEL
        if dummy or not settings.ENABLE_ENTITY_CACHE:
            label = settings.DUMMY_CACHE_LABEL
        obj = cls._instance(label)
        return obj
