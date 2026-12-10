-- NULL indica que la capacidad se calcula a partir de los activos de generación.
ALTER TABLE plantas ALTER COLUMN capacidad_instalada_kw DROP NOT NULL;
