FROM mcr.microsoft.com/dotnet/sdk:10.0 AS build
WORKDIR /src
COPY Sarjova.Api/Sarjova.Api.csproj Sarjova.Api/
RUN dotnet restore Sarjova.Api/Sarjova.Api.csproj
COPY Sarjova.Api/ Sarjova.Api/
RUN dotnet publish Sarjova.Api/Sarjova.Api.csproj -c Release -o /app --no-restore

FROM mcr.microsoft.com/dotnet/aspnet:10.0
WORKDIR /app
COPY --from=build /app .
ENV ASPNETCORE_HTTP_PORTS=8080
EXPOSE 8080
ENTRYPOINT ["dotnet", "Sarjova.Api.dll"]
