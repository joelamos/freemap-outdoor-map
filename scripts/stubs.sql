-- Stand-ins for the tables that don't come from the OSM import: land everywhere,
-- and no countries, borders, geonames or country names.
CREATE TABLE land_z5_7 AS SELECT ST_MakeEnvelope(-20037508, -20037508, 20037508, 20037508, 3857) AS geometry;
CREATE TABLE land_z8_10 AS TABLE land_z5_7;
CREATE TABLE land_z11_13 AS TABLE land_z5_7;
CREATE TABLE land_z14_plus AS TABLE land_z5_7;
CREATE TABLE countries (country text, geometry geometry(Geometry, 3857));
